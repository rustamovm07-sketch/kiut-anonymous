"""v6: profile photos, stories, welcome Premium, Premium reminders, release news, migration 0006."""

from __future__ import annotations

import asyncio
import base64
import io
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import text

from app.bot import engagement
from app.core.config import Settings
from app.database.base import utcnow
from app.database.models import AppConfig
from app.services import billing_service
from tests.conftest import make_user
from tests.test_webapp import H, make_web, register

ROOT = Path(__file__).resolve().parent.parent


def png_b64(size=(900, 600), color=(200, 40, 90)) -> str:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode()


class FakeNotifier:
    def __init__(self):
        self.bot = object()
        self.sent: list[tuple] = []
        self.calls: list[tuple] = []

    async def send_now(self, user_id, key, kind="system", **kwargs):
        self.sent.append((user_id, key, kwargs))

    def user(self, user_id, key, kind="system", force=False, **kwargs):
        self.calls.append((user_id, key))

    def friend_story(self, owner_id, friend_ids):
        self.calls.append(("friend_story", owner_id, tuple(friend_ids)))

    def staff_text(self, key, **kwargs):
        self.calls.append(("staff", key))


@pytest.fixture
def media_web(tmp_path):
    notifier = FakeNotifier()
    app, hub = make_web(tmp_path, notifier=notifier, free_stories_per_day=1, content_auto_hide_reports=2)
    with TestClient(app) as client:
        yield client, hub, notifier, tmp_path


def test_profile_photo_is_reencoded_and_served(media_web):
    client, _, _, tmp_path = media_web
    register(client, 1)
    r = client.post("/api/me/photo", headers=H(1), json={"image": png_b64()})
    assert r.status_code == 200, r.text
    url = r.json()["photo"]
    assert url.startswith("/media/photos/") and url.endswith(".jpg")
    img = client.get(url)
    assert img.status_code == 200 and img.headers["content-type"] == "image/jpeg"
    decoded = Image.open(io.BytesIO(img.content))
    assert decoded.format == "JPEG" and max(decoded.size) <= 720
    assert client.post("/api/bootstrap", headers=H(1), json={}).json()["profile"]["photo"] == url

    # Not an image / path tricks
    bad = client.post("/api/me/photo", headers=H(1), json={"image": base64.b64encode(b"<svg/>").decode()})
    assert bad.status_code == 400 and bad.json()["detail"] == "image_failed"
    assert client.get("/media/photos/..%2F..%2Fweb.db").status_code == 404
    assert client.get("/media/secret/x.jpg").status_code == 404

    files = list((tmp_path / "media" / "photos").glob("*.jpg"))
    assert len(files) == 1
    assert client.post("/api/me/photo/delete", headers=H(1), json={}).json() == {"photo": None}
    assert not files[0].exists()


def test_stories_feed_view_like_limit_and_report(media_web):
    client, _, notifier, _ = media_web
    register(client, 1)
    register(client, 2)
    register(client, 3)
    posted = client.post("/api/stories", headers=H(1), json={"image": png_b64(), "caption": "campus"})
    assert posted.status_code == 200, posted.text
    story = posted.json()["story"]
    assert story["url"].startswith("/media/stories/") and story["caption"] == "campus"
    assert story["created"].endswith("+00:00")

    # Free plan: 1 story a day in this test (Premium: more) -> 402 = upsell
    again = client.post("/api/stories", headers=H(1), json={"image": png_b64()})
    assert again.status_code == 402 and again.json()["detail"] == "story_limit"
    links = client.post("/api/stories", headers=H(2), json={"image": png_b64(), "caption": "go to spam.com"})
    assert links.json()["detail"] == "links_blocked"

    feed = client.get("/api/stories", headers=H(2)).json()
    assert feed["mine"] == [] and len(feed["feed"]) == 1
    group = feed["feed"][0]
    assert group["unseen"] is True and group["stories"][0]["id"] == story["id"]
    assert "views" not in group["stories"][0]  # counts are only for the owner

    assert client.post(f"/api/stories/{story['id']}/view", headers=H(2), json={}).status_code == 200
    assert client.post(f"/api/stories/{story['id']}/view", headers=H(2), json={}).status_code == 200  # counted once
    like = client.post(f"/api/stories/{story['id']}/like", headers=H(2), json={}).json()
    assert like == {"liked": True, "likes": 1}
    assert client.get("/api/stories", headers=H(2)).json()["feed"][0]["unseen"] is False
    owner_id = client.get("/api/profile", headers=H(1)).json()["user"]["id"]
    assert (owner_id, "notify_story_like") in notifier.calls

    mine = client.get("/api/stories", headers=H(1)).json()["mine"][0]
    assert mine["views"] == 1 and mine["likes"] == 1
    # Who viewed: the number for everyone, the list only with Premium
    viewers = client.get(f"/api/stories/{story['id']}/viewers", headers=H(1)).json()
    assert viewers["views"] == 1 and viewers["premium"] is False and viewers["items"] == []
    assert client.get(f"/api/stories/{story['id']}/viewers", headers=H(2)).status_code == 404  # not the owner

    # Two reports hide it (auto-hide threshold 2 in this test), staff hear about it
    client.post(f"/api/stories/{story['id']}/report", headers=H(2), json={})
    client.post(f"/api/stories/{story['id']}/report", headers=H(2), json={})  # same person counts once
    assert len(client.get("/api/stories", headers=H(3)).json()["feed"]) == 1
    client.post(f"/api/stories/{story['id']}/report", headers=H(3), json={})
    assert client.get("/api/stories", headers=H(3)).json()["feed"] == []
    assert ("staff", "admin_story_hidden") in notifier.calls

    # Only the owner (or staff) deletes
    assert client.post(f"/api/stories/{story['id']}/delete", headers=H(2), json={}).status_code in (403, 404)
    assert client.post(f"/api/stories/{story['id']}/delete", headers=H(1), json={}).status_code == 200


def test_blocked_people_do_not_see_each_others_stories(media_web):
    client, hub, _, _ = media_web
    register(client, 1)
    register(client, 2)
    client.post("/api/stories", headers=H(1), json={"image": png_b64()})
    assert len(client.get("/api/stories", headers=H(2)).json()["feed"]) == 1

    async def block():
        from app.database.repositories import chat_repo, user_repo

        async with hub._sf() as s:
            a = await user_repo.get_by_telegram_id(s, 1)
            b = await user_repo.get_by_telegram_id(s, 2)
            await chat_repo.add_block(s, b.id, a.id, None)
            await s.commit()

    asyncio.run(block())
    assert client.get("/api/stories", headers=H(2)).json()["feed"] == []


async def test_premium_reminders_once_each(session_factory):
    async with session_factory() as s:
        ending = await make_user(s, is_premium=True, premium_until=utcnow() + timedelta(hours=20))
        ended = await make_user(s, is_premium=True, premium_until=utcnow() - timedelta(hours=3))
        await make_user(s, is_premium=True, premium_until=utcnow() + timedelta(days=20))  # not yet
        ids = {ending.id: "notify_premium_ending", ended.id: "notify_premium_ended"}
    notifier = FakeNotifier()
    settings = Settings(bot_token="123456:TEST-TOKEN")
    assert await engagement.premium_reminders(notifier, session_factory, settings) == 2
    assert {(uid, key) for uid, key, _ in notifier.sent} == set(ids.items())
    assert all(kw["week_price"] == 15 and kw["price"] == 50 for _, _, kw in notifier.sent)
    # never twice for the same period
    assert await engagement.premium_reminders(notifier, session_factory, settings) == 0


async def test_release_news_sent_once(session_factory):
    async with session_factory() as s:
        for _ in range(3):
            await make_user(s)
        await make_user(s, bot_blocked=True)
    notifier = FakeNotifier()
    settings = Settings(bot_token="123456:TEST-TOKEN")
    assert await engagement.announce_release(notifier, session_factory, settings) == 3
    assert {key for _, key, _ in notifier.sent} == {f"notify_whats_new_{engagement.APP_VERSION}"}
    assert await engagement.announce_release(notifier, session_factory, settings) == 0
    async with session_factory() as s:
        assert (await s.get(AppConfig, engagement.ANNOUNCED_KEY)).value == engagement.APP_VERSION


async def test_welcome_grant_is_once_per_telegram_account(session_factory):
    settings = Settings(bot_token="123456:TEST-TOKEN", welcome_premium_days=7)
    async with session_factory() as s:
        user = await make_user(s)
        assert await billing_service.grant_welcome(s, settings, user) == 7
        assert user.has_premium()
        assert await billing_service.grant_welcome(s, settings, user) == 0


def test_digest_time_is_tashkent_evening():
    from datetime import datetime, timezone

    assert engagement._digest_due(datetime(2026, 12, 7, 13, 30, tzinfo=timezone.utc)) is None  # 18:30 Tashkent
    assert engagement._digest_due(datetime(2026, 12, 7, 14, 5, tzinfo=timezone.utc)) == "2026-12-07"  # 19:05


def test_migration_0006_upgrade_and_downgrade_keep_data(tmp_path):
    """Upgrade a v5 database with data in it, then go back: nothing that points to chats is lost."""
    from alembic import command
    from alembic.config import Config

    from app.database.base import create_engine

    url = f"sqlite+aiosqlite:///{(tmp_path / 'mig.db').as_posix()}"
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "app" / "database" / "migrations"))
    cfg.attributes["database_url"] = url
    command.upgrade(cfg, "9e4a2b6c3d05")

    async def sql(statements, fetch=None):
        engine = create_engine(url)
        async with engine.begin() as conn:
            for st in statements:
                await conn.execute(text(st))
            result = (await conn.execute(text(fetch))).all() if fetch else None
        await engine.dispose()
        return result

    now = utcnow().strftime("%Y-%m-%d %H:%M:%S")

    def user_row(uid):
        return (f"INSERT INTO users (id, telegram_id, referral_code, created_at, updated_at, last_active_at)"
                f" VALUES ({uid}, {uid * 111}, 'ref{uid}', '{now}', '{now}', '{now}')")

    asyncio.run(sql([
        user_row(1), user_row(2),
        f"INSERT INTO anonymous_matches (id, user_a_id, user_b_id, status, started_at) VALUES (1, 1, 2, 'active', '{now}')",
        f"INSERT INTO reports (reporter_id, reported_id, match_id, target_type, reason, status, created_at)"
        f" VALUES (1, 2, 1, 'chat', 'spam', 'open', '{now}')",
    ]))

    command.upgrade(cfg, "head")
    rows = asyncio.run(sql([], "SELECT origin, last_message_at FROM anonymous_matches"))
    assert rows == [("queue", None)]
    assert asyncio.run(sql([], "SELECT match_id FROM reports")) == [(1,)]
    # two active chats for one person are allowed now
    asyncio.run(sql([
        user_row(3),
        f"INSERT INTO anonymous_matches (id, user_a_id, user_b_id, status, started_at, origin) VALUES (2, 1, 3, 'active', '{now}', 'open')",
    ]))

    command.downgrade(cfg, "9e4a2b6c3d05")
    # the table rebuild must not cut the report's link to its chat
    assert asyncio.run(sql([], "SELECT match_id FROM reports")) == [(1,)]
    assert asyncio.run(sql([], "SELECT COUNT(*) FROM users"))[0][0] == 3
    assert asyncio.run(sql([], "SELECT COUNT(*) FROM anonymous_matches WHERE status = 'active'"))[0][0] == 0
    command.upgrade(cfg, "head")
    assert asyncio.run(sql([], "SELECT COUNT(*) FROM anonymous_matches"))[0][0] == 2


_ = SimpleNamespace  # keep import (handy when extending these tests)
