"""v23 bonus quests: admins create them (channel / Instagram / story) with rewards, the bot checks
Telegram channels itself, screenshots are reviewed by admins, rewards are paid once, the daily
reminder goes only to people with quests left (and respects "do not remind")."""

from __future__ import annotations

import base64
import io
import json
import re
from datetime import datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from app.core.text import TASHKENT_TZ
from tests.test_features_api import RecordingNotifier
from tests.test_webapp import H, make_web, register

ROOT = Path(__file__).resolve().parents[1]
LOCALES = {lang: json.loads((ROOT / "app/localization/locales" / f"{lang}.json").read_text(encoding="utf-8"))
           for lang in ("uz", "ru", "en")}
ADMIN = 777


def _png() -> str:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (60, 40), (30, 120, 200)).save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode()


def test_quests_channel_proof_rewards_and_review(tmp_path, monkeypatch):
    from app.services import quest_service

    notifier = RecordingNotifier()
    app, _ = make_web(tmp_path, notifier=notifier, admin_ids=str(ADMIN))
    with TestClient(app) as client:
        register(client, ADMIN)
        student = register(client, 5)
        moderator = register(client, 6)
        client.post(f"/api/admin/users/{moderator['id']}/role", headers=H(ADMIN), json={"role": "moderator"})
        base = {"kind": "telegram", "title": "KIUT kanaliga obuna boʻling", "url": "https://t.me/kiut_anon_test", "reward_points": 5000}

        # only admins manage quests; validation
        assert client.post("/api/admin/quests", headers=H(6), json=base).status_code == 403
        assert client.post("/api/admin/quests", headers=H(5), json=base).status_code == 403
        assert client.post("/api/admin/quests", headers=H(ADMIN), json={**base, "reward_points": 0}).json()["detail"] == "quest_no_reward"
        assert client.post("/api/admin/quests", headers=H(ADMIN), json={**base, "url": "http://x"}).json()["detail"] == "quest_bad_url"
        assert client.post("/api/admin/quests", headers=H(ADMIN), json={**base, "reward_points": 10**7}).json()["detail"] == "quest_bad_reward"
        r = client.post("/api/admin/quests", headers=H(ADMIN), json=base)
        assert r.status_code == 200, r.text
        tg = r.json()["quest"]
        assert tg["verify"] == "auto" and tg["chat"] == "@kiut_anon_test" and r.json()["bot_admin"] is None  # no bot in tests
        insta = client.post("/api/admin/quests", headers=H(ADMIN), json={
            "kind": "instagram", "title": "Instagram sahifamizga obuna boʻling", "url": "https://instagram.com/kiut.anon",
            "reward_points": 2000, "reward_premium_days": 7, "reward_gift": "rose"}).json()["quest"]
        assert insta["verify"] == "proof"

        # the student sees both, with the sum of what can be won
        mine = client.get("/api/quests", headers=H(5)).json()
        assert mine["todo"] == 2 and mine["todo_points"] == 7000 and mine["todo_premium_days"] == 7 and mine["reminders"]
        assert {q["url"] for q in mine["items"]} == {"https://t.me/kiut_anon_test", "https://instagram.com/kiut.anon"}

        # Telegram: not subscribed / cannot check / subscribed -> paid once
        answers = iter([False, None, True])

        async def fake_member(bot, chat, telegram_id):
            assert chat == "@kiut_anon_test" and telegram_id == 5
            return next(answers)

        monkeypatch.setattr(quest_service, "telegram_member", fake_member)
        before = client.get("/api/me/rewards", headers=H(5)).json()["points"]
        assert client.post(f"/api/quests/{tg['id']}/claim", headers=H(5), json={}).json()["detail"] == "quest_not_member"
        assert client.post(f"/api/quests/{tg['id']}/claim", headers=H(5), json={}).status_code == 503
        res = client.post(f"/api/quests/{tg['id']}/claim", headers=H(5), json={}).json()
        assert res["status"] == "approved" and res["points"] == before + 5000
        assert client.post(f"/api/quests/{tg['id']}/claim", headers=H(5), json={}).json()["detail"] == "quest_done"

        # Instagram: a screenshot -> pending -> rejected (file removed) -> again -> approved
        assert client.post(f"/api/quests/{insta['id']}/claim", headers=H(5), json={}).json()["detail"] == "quest_need_proof"
        assert client.post(f"/api/quests/{insta['id']}/claim", headers=H(5), json={"image": _png()}).json()["status"] == "pending"
        assert client.post(f"/api/quests/{insta['id']}/claim", headers=H(5), json={"image": _png()}).json()["detail"] == "quest_pending"
        assert client.get("/api/admin/counts", headers=H(ADMIN)).json()["quests"] == 1
        assert "quests" not in client.get("/api/admin/counts", headers=H(6)).json()
        assert client.get("/api/admin/quests/pending", headers=H(6)).status_code == 403
        pend = client.get("/api/admin/quests/pending", headers=H(ADMIN)).json()
        claim = pend["items"][0]
        assert pend["total"] == 1 and claim["user"]["telegram_id"] == 5 and claim["quest"]["title"].startswith("Instagram")
        proof_file = tmp_path / "media" / "proofs" / claim["proof"].rsplit("/", 1)[1]
        assert proof_file.is_file() and client.get(claim["proof"]).status_code == 200
        assert "private" in client.get(claim["proof"]).headers["cache-control"]
        r = client.post(f"/api/admin/quests/claims/{claim['id']}", headers=H(ADMIN), json={"approve": False, "note": "Akkaunt koʻrinmayapti"})
        assert r.json()["status"] == "rejected" and not proof_file.exists()
        assert ("user", student["id"], "notify_quest_rejected") in notifier.calls
        assert client.post(f"/api/admin/quests/claims/{claim['id']}", headers=H(ADMIN), json={"approve": True}).json()["detail"] == "quest_reviewed"
        item = next(q for q in client.get("/api/quests", headers=H(5)).json()["items"] if q["id"] == insta["id"])
        assert item["status"] == "rejected" and item["note"] == "Akkaunt koʻrinmayapti"
        client.post(f"/api/quests/{insta['id']}/claim", headers=H(5), json={"image": _png()})
        claim = client.get("/api/admin/quests/pending", headers=H(ADMIN)).json()["items"][0]
        assert client.post(f"/api/admin/quests/claims/{claim['id']}", headers=H(ADMIN), json={"approve": True}).json()["status"] == "approved"
        assert ("user", student["id"], "notify_quest_approved") in notifier.calls
        assert client.get("/api/me/rewards", headers=H(5)).json()["points"] == before + 7000
        user = client.post("/api/bootstrap", headers=H(5), json={}).json()["user"]
        assert user.get("premium") or user.get("is_premium") or user.get("tier") not in (None, "free")
        mine = client.get("/api/quests", headers=H(5)).json()
        assert mine["todo"] == 0 and mine["done"] == 2

        # the admin list counts, the log, delete
        listed = {q["id"]: q for q in client.get("/api/admin/quests", headers=H(ADMIN)).json()["items"]}
        assert listed[insta["id"]]["approved"] == 1 and listed[insta["id"]]["rejected"] == 0
        actions = [x["action"] for x in client.get("/api/admin/logs", headers=H(ADMIN)).json()["items"]]
        assert {"quest_create", "quest_approve", "quest_reject"} <= set(actions)
        client.post(f"/api/admin/quests/{tg['id']}", headers=H(ADMIN), json={**base, "active": False})
        assert [q["id"] for q in client.get("/api/quests", headers=H(5)).json()["items"]] == [insta["id"]]
        assert client.post(f"/api/admin/quests/{tg['id']}/delete", headers=H(ADMIN), json={}).json()["ok"]


async def test_daily_reminder_only_for_people_with_quests_left(session):
    from app.database.models import Quest, QuestClaim
    from app.services import quest_service
    from tests.conftest import make_user

    a = await make_user(session)
    b = await make_user(session)
    c = await make_user(session)
    q = Quest(kind="telegram", verify="auto", title="Channel", chat="@x_channel", reward_points=5000)
    session.add(q)
    await session.commit()
    session.add(QuestClaim(quest_id=q.id, user_id=b.id, status="approved"))  # b has done it
    await session.commit()
    await quest_service.set_reminders(session, c, False)  # c muted it

    morning = datetime(2026, 12, 15, 10, 0, tzinfo=TASHKENT_TZ)
    evening = morning.replace(hour=18, minute=5)
    assert await quest_service.due_reminders(session, morning) == []  # before 18:00
    due = await quest_service.due_reminders(session, evening)
    assert [(uid, n, pts) for uid, n, pts, _ in due] == [(a.id, 1, 5000)]
    assert await quest_service.due_reminders(session, evening + timedelta(hours=2)) == []  # once a day
    assert [d[0] for d in await quest_service.due_reminders(session, evening + timedelta(days=1))] == [a.id]

    admin = await make_user(session)
    admin.role = "admin"
    await session.commit()
    await quest_service.set_reminders(session, admin, False)  # keeps the expected lists below to `a`
    from app.core.config import Settings

    settings = Settings(bot_token="123456:TEST-TOKEN")
    cfg = await quest_service.set_reminder_config(session, settings, admin, {"on": False})
    assert cfg["on"] is False
    assert await quest_service.due_reminders(session, evening + timedelta(days=2)) == []
    cfg = await quest_service.set_reminder_config(session, settings, admin, {"on": True, "hour": 12})
    assert cfg == {"on": True, "hour": 12, "hours": list(quest_service.REMIND_HOURS)}
    assert [d[0] for d in await quest_service.due_reminders(session, morning.replace(hour=12) + timedelta(days=3))] == [a.id]


async def test_bot_quest_screen_and_buttons(session):
    from app.bot.handlers import menu
    from app.bot.keyboards import inline
    from app.database.models import Quest
    from tests.conftest import make_user

    student = await make_user(session)
    text, markup = await menu.quests_view(session, student, "uz")
    assert text == LOCALES["uz"]["bot_quests_empty"]
    session.add_all([
        Quest(kind="telegram", verify="auto", title="Kanal <b>", chat="@kiut_x", url="", reward_points=5000),
        Quest(kind="story", verify="proof", title="Storis", url="https://instagram.com/x", reward_premium_days=3),
    ])
    await session.commit()
    text, markup = await menu.quests_view(session, student, "uz")
    assert "Kanal &lt;b&gt;" in text and "5 000 point" in text and "3 kun Premium" in text
    datas = [b.callback_data for row in markup.inline_keyboard for b in row if b.callback_data]
    assert any(re.fullmatch(r"q:check:\d+", d) for d in datas) and "q:mute:0" in datas
    urls = [b.url for row in markup.inline_keyboard for b in row if b.url]
    assert "https://t.me/kiut_x" in urls
    reminder = [b.callback_data for row in inline.quest_reminder("ru", "https://example.org/app").inline_keyboard for b in row if b.callback_data]
    assert reminder == ["q:list:0", "q:mute:0"]
    home = [b.callback_data for row in inline.main_menu("en", "https://example.org/app").inline_keyboard for b in row if b.callback_data]
    assert home[:2] == ["ak:mine:0:", "m:quests"]  # v24.1: anonymous questions first, then the quests


def test_quest_texts_and_assets():
    js = (ROOT / "app/webapp/static/quests.js").read_text(encoding="utf-8")
    used = {k for k in re.findall(r"'(app_qs_[a-z0-9_]+)'", js) if not k.endswith("_")}
    used |= {f"app_qs_kind_{k}" for k in ("telegram", "instagram", "story", "link", "other")}
    used |= {"app_qs_proof_hint_story", "app_qs_proof_hint_follow", "app_qs_url_hint_telegram", "app_qs_url_hint_other", "app_admin_quests"}
    bot = {f"notify_quests_{v}" for v in ("p", "d", "pd", "g")} | {
        "notify_quest_approved", "notify_quest_rejected", "cmd_bonus", "btn_quests", "btn_quests_mute", "btn_quests_unmute",
        "bot_quests_title", "bot_quest_won", "bot_reward_points", "bot_reward_premium", "bot_reward_gift"}
    from app.services import quest_service  # every error the service raises has a text

    src = (ROOT / "app/services/quest_service.py").read_text(encoding="utf-8")
    errors = {f"app_err_{c}" for c in re.findall(r'ServiceError\("(quest_[a-z_]+)"', src)}
    assert errors and quest_service.POINTS_MAX == 100_000
    for lang, d in LOCALES.items():
        assert not [k for k in used | bot | errors if not d.get(k)], lang
        assert d["notify_quests_pd"].format(n=2, points="7 000", days=7)
    html = (ROOT / "app/webapp/static/index.html").read_text(encoding="utf-8")
    assert 'src="/static/quests.js?v=' in html and 'href="/static/quests.css?v=' in html and 'id="home-quests"' in html
    assert html.index("campus_admin.js") < html.index("quests.js")  # adds its section to K.adminCampus
    assert "['quests', 'star', 'quests']" in (ROOT / "app/webapp/static/admin.js").read_text(encoding="utf-8")
