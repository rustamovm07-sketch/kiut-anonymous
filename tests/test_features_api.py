"""Mini App API for community, dating, rewards, premium and the admin panel."""

from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import NullPool

from app.core.config import Settings
from app.core.security import MemoryRateLimiter
from app.database.base import create_engine, create_session_factory
from app.database.models import Base
from app.webapp.hub import ChatHub
from app.webapp.server import create_app, make_authenticator
from tests.test_webapp import H, connect, register

ADMIN = 900


class RecordingNotifier:
    """Stands in for app.bot.notifier.Notifier and records what would be sent."""

    def __init__(self, bot=None):
        self.bot = bot
        self.calls: list[tuple] = []

    def user(self, user_id, key, kind="system", force=False, **kwargs):
        self.calls.append(("user", user_id, key))

    def banned(self, user_id):
        self.calls.append(("banned", user_id))

    def new_post(self, post):
        self.calls.append(("new_post", post.id))

    def new_poll(self, poll):
        self.calls.append(("new_poll", poll.id))


class FakeBot:
    def __init__(self):
        self.invoices = []

    async def create_invoice_link(self, **kwargs):
        self.invoices.append(kwargs)
        return "https://t.me/$invoice"


@pytest.fixture
def api(tmp_path):
    url = f"sqlite+aiosqlite:///{(tmp_path / 'api.db').as_posix()}"
    settings = Settings(
        bot_token="123456:TEST-TOKEN", database_url=url, webapp_dev_mode=True, admin_ids=str(ADMIN),
        rate_limit_messages=500, open_search=False, welcome_premium_days=0, media_dir=str(tmp_path / "media"),
        chat_streaks=False,
        post_premoderation=True,  # these tests check the moderation queue
        dating_enabled=True,  # v21: hidden in the app, but the kept dating code is still tested
    )
    engine = create_engine(url, poolclass=NullPool)

    async def create_tables():
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

    asyncio.run(create_tables())
    sf = create_session_factory(engine)
    limiter = MemoryRateLimiter()
    hub = ChatHub(sf, settings, limiter, make_authenticator(settings))
    notifier = RecordingNotifier(FakeBot())
    hub.notifier = notifier
    app = create_app(settings, sf, hub, limiter, notifier)
    with TestClient(app) as client:
        yield client, notifier


def test_unregistered_user_cannot_use_features(api):
    client, _ = api
    client.post("/api/bootstrap", headers=H(5), json={})
    assert client.get("/api/feed?kind=confession", headers=H(5)).status_code == 403
    assert client.get("/api/admin/stats", headers=H(5)).status_code == 403


def test_post_moderation_flow(api):
    client, notifier = api
    register(client, 1)
    register(client, 2)
    register(client, ADMIN)

    r = client.post("/api/posts", headers=H(1), json={"kind": "confession", "text": "My anonymous confession"})
    assert r.status_code == 200, r.text
    post_id = r.json()["post"]["id"]
    assert ("new_post", post_id) in notifier.calls
    assert client.get("/api/feed?kind=confession", headers=H(2)).json()["items"] == []

    bad = client.post("/api/posts", headers=H(1), json={"kind": "confession", "text": "go to spam.com"})
    assert bad.status_code == 400 and bad.json()["detail"] == "links_blocked"

    # Plain users cannot reach the admin API.
    assert client.get("/api/admin/queue", headers=H(2)).status_code == 403
    queue = client.get("/api/admin/queue", headers=H(ADMIN)).json()
    assert [p["id"] for p in queue["posts"]] == [post_id]
    r = client.post(f"/api/admin/queue/post/{post_id}", headers=H(ADMIN), json={"approve": True})
    assert r.status_code == 200
    assert client.post(f"/api/admin/queue/post/{post_id}", headers=H(ADMIN), json={"approve": True}).status_code == 409

    feed = client.get("/api/feed?kind=confession", headers=H(2)).json()
    assert [p["id"] for p in feed["items"]] == [post_id]
    assert feed["items"][0]["mine"] is False
    assert "author_id" not in feed["items"][0]

    like = client.post(f"/api/posts/{post_id}/like", headers=H(2), json={}).json()
    assert like == {"liked": True, "likes": 1}
    c = client.post(f"/api/posts/{post_id}/comments", headers=H(2), json={"text": "Same here"}).json()
    assert c["comments"] == 1
    detail = client.get(f"/api/posts/{post_id}", headers=H(1)).json()
    assert detail["comments"][0]["text"] == "Same here" and detail["post"]["mine"] is True
    assert ("user", 1, "notify_comment") in notifier.calls

    mine = client.get("/api/my/content", headers=H(1)).json()
    assert mine["posts"][0]["status"] == "approved"

    rep = client.post("/api/report", headers=H(2), json={"target_type": "post", "target_id": post_id, "reason": "spam"})
    assert rep.json()["status"] == "created"
    reports = client.get("/api/admin/reports", headers=H(ADMIN)).json()["items"]
    assert reports[0]["target_type"] == "post"
    assert client.post(f"/api/admin/reports/{reports[0]['id']}", headers=H(ADMIN), json={"action": "remove"}).status_code == 200
    assert client.get("/api/feed?kind=confession", headers=H(2)).json()["items"] == []


def test_polls_api(api):
    client, _ = api
    register(client, 1)
    register(client, 2)
    register(client, ADMIN)
    r = client.post("/api/polls", headers=H(1), json={"question": "Best campus cafe?", "options": ["A", "B"], "days": 1})
    poll_id = r.json()["id"]
    client.post(f"/api/admin/queue/poll/{poll_id}", headers=H(ADMIN), json={"approve": True})
    poll = client.get("/api/polls", headers=H(2)).json()["items"][0]
    assert poll["total"] is None  # results hidden before voting
    voted = client.post(f"/api/polls/{poll_id}/vote", headers=H(2), json={"option_id": poll["options"][0]["id"]}).json()["poll"]
    assert voted["total"] == 1 and voted["options"][0]["votes"] == 1
    again = client.post(f"/api/polls/{poll_id}/vote", headers=H(2), json={"option_id": poll["options"][1]["id"]})
    assert again.status_code == 409


def test_dating_flow_and_direct_chat(api):
    client, notifier = api
    register(client, 1)
    register(client, 2)
    assert client.get("/api/dating/candidates", headers=H(1)).status_code == 409  # no profile yet
    p1 = client.put("/api/dating/profile", headers=H(1), json={"nickname": "Alpha", "age": 20, "confirm_18": True}).json()["profile"]
    p2 = client.put("/api/dating/profile", headers=H(2), json={"nickname": "Beta", "age": 22, "confirm_18": True, "faculty": "it"}).json()["profile"]
    assert client.put("/api/dating/profile", headers=H(2), json={"nickname": "Kid", "age": 16, "confirm_18": True}).status_code == 400

    # Filters and "who liked you" are Premium only.
    assert client.get("/api/dating/candidates?min_age=21", headers=H(1)).status_code == 402
    assert client.get("/api/dating/likes", headers=H(2)).status_code == 402

    cards = client.get("/api/dating/candidates", headers=H(1)).json()["items"]
    assert [c["id"] for c in cards] == [p2["id"]] and "user_id" not in cards[0]
    assert client.post("/api/dating/rate", headers=H(1), json={"profile_id": p2["id"], "liked": True}).json()["mutual"] is False
    assert client.get("/api/dating/profile", headers=H(2)).json()["likes_received"] == 1
    res = client.post("/api/dating/rate", headers=H(2), json={"profile_id": p1["id"], "liked": True}).json()
    assert res["mutual"] is True and res["match"]["nickname"] == "Alpha"
    assert ("user", 1, "notify_dating_match") in [c[:3] for c in notifier.calls]
    assert [m["nickname"] for m in client.get("/api/dating/matches", headers=H(1)).json()["items"]] == ["Beta"]

    ca, a, _ = connect(client, 1)
    cb, b, _ = connect(client, 2)
    try:
        a.send_json({"type": "direct", "profile_id": p2["id"]})
        ma, mb = a.receive_json(), b.receive_json()
        assert ma["type"] == mb["type"] == "matched"
        assert ma["nickname"] == "Beta" and mb["nickname"] == "Alpha"
        a.send_json({"type": "message", "kind": "text", "text": "hi", "client_id": "x"})
        assert b.receive_json()["text"] == "hi"
        a.send_json({"type": "stop"})
        assert a.receive_json()["type"] in {"ack", "ended"}
    finally:
        ca.__exit__(None, None, None)
        cb.__exit__(None, None, None)

    client.post("/api/dating/block", headers=H(2), json={"profile_id": p1["id"]})
    assert client.get("/api/dating/matches", headers=H(1)).json()["items"] == []


def test_direct_chat_requires_match(api):
    client, _ = api
    register(client, 1)
    register(client, 2)
    client.put("/api/dating/profile", headers=H(1), json={"nickname": "Alpha", "age": 20, "confirm_18": True})
    p2 = client.put("/api/dating/profile", headers=H(2), json={"nickname": "Beta", "age": 22, "confirm_18": True}).json()["profile"]
    ca, a, _ = connect(client, 1)
    try:
        a.send_json({"type": "direct", "profile_id": p2["id"]})
        msg = a.receive_json()
        assert msg == {"type": "direct_failed", "reason": "not_match"}
    finally:
        ca.__exit__(None, None, None)


def test_rewards_and_premium_api(api):
    client, notifier = api
    register(client, 1)
    rewards = client.get("/api/me/rewards", headers=H(1)).json()
    assert rewards["points"] == 0 and not rewards["claimed_today"]
    assert rewards["referral"]["link"].startswith("https://t.me/")
    claim = client.post("/api/me/daily", headers=H(1), json={}).json()
    assert claim["claimed"] and claim["awarded"] == 10 and claim["claimed_today"]
    assert client.post("/api/me/daily", headers=H(1), json={}).json()["claimed"] is False
    assert client.post("/api/me/redeem", headers=H(1), json={}).status_code == 409

    premium = client.get("/api/premium", headers=H(1)).json()
    assert [p["method"] for p in premium["prices"]] == ["stars"] and premium["premium"] is False
    inv = client.post("/api/premium/invoice", headers=H(1), json={"method": "stars"})
    assert inv.json()["link"] == "https://t.me/$invoice"
    sent = notifier.bot.invoices[0]
    assert sent["currency"] == "XTR" and sent["prices"][0].amount == 50 and sent["provider_token"] == ""
    assert client.post("/api/premium/invoice", headers=H(1), json={"method": "card"}).status_code == 422
    # Creating an invoice never grants Premium.
    assert client.get("/api/profile", headers=H(1)).json()["user"]["premium"] is False

    settings = client.post("/api/me/settings", headers=H(1), json={"notify_comments": False}).json()
    assert settings["notify_comments"] is False and settings["notify_matches"] is True and settings["notify_system"] is True
    assert settings["premium"] is False and settings["hide_read"] is False and settings["show_premium_badge"] is True


def test_premium_plans_and_invoice(api):
    client, notifier = api
    register(client, 1)
    premium = client.get("/api/premium", headers=H(1)).json()
    plans = {p["plan"]: p for p in premium["plans"]}
    assert set(plans) == {"1w", "1m", "3m", "12m"}
    assert plans["1w"]["days"] == 7 and plans["1w"]["months"] == 0
    assert plans["1m"]["days"] == 30 and plans["3m"]["days"] == 90 and plans["12m"]["days"] == 360
    assert plans["1w"]["prices"][0]["display"] == "15 Stars"  # 30% of a month
    assert plans["1m"]["prices"][0]["display"] == "50 Stars"
    assert plans["3m"]["prices"][0]["display"] == "128 Stars"  # 3 x 50 - 15%
    assert plans["12m"]["prices"][0]["display"] == "360 Stars"  # 12 x 50 - 40%

    assert client.post("/api/premium/invoice", headers=H(1), json={"method": "stars", "plan": "3m"}).status_code == 200
    sent = notifier.bot.invoices[-1]
    assert sent["prices"][0].amount == 128 and ":3m:" in sent["payload"]
    assert client.post("/api/premium/invoice", headers=H(1), json={"method": "stars", "plan": "1w"}).status_code == 200
    assert notifier.bot.invoices[-1]["prices"][0].amount == 15 and ":1w:" in notifier.bot.invoices[-1]["payload"]
    assert client.post("/api/premium/invoice", headers=H(1), json={"method": "stars", "plan": "7y"}).status_code == 422


def test_premium_privacy_settings(api):
    client, _ = api
    register(client, 1)
    register(client, 2)
    register(client, ADMIN)
    # Premium-only switches cannot be turned on without Premium.
    r = client.post("/api/me/settings", headers=H(1), json={"hide_read": True})
    assert r.status_code == 402 and r.json()["detail"] == "premium_required"
    # Turning them off is always allowed.
    assert client.post("/api/me/settings", headers=H(1), json={"hide_read": False}).status_code == 200

    uid = client.get("/api/profile", headers=H(1)).json()["user"]["id"]
    assert client.post(f"/api/admin/users/{uid}/premium", headers=H(ADMIN), json={"days": 30}).status_code == 200
    s = client.post("/api/me/settings", headers=H(1), json={"hide_read": True, "hide_typing": True}).json()
    assert s["premium"] is True and s["hide_read"] is True and s["hide_typing"] is True

    ca, a, _ = connect(client, 1)
    cb, b, _ = connect(client, 2)
    try:
        a.send_json({"type": "search"})
        assert a.receive_json()["type"] == "searching"
        b.send_json({"type": "search"})
        mb = b.receive_json()
        ma = a.receive_json()
        assert mb["type"] == "matched" and mb["partner_premium"] is True  # 1 is Premium with the badge on
        assert ma["type"] == "matched" and ma["partner_premium"] is False
        b.send_json({"type": "message", "text": "hi", "client_id": "c1"})
        msg = a.receive_json()
        assert msg["type"] == "message"
        assert b.receive_json()["type"] == "ack"
        # Premium user reads and types: the partner must not learn about it.
        a.send_json({"type": "read", "id": msg["id"]})
        a.send_json({"type": "typing"})
        a.send_json({"type": "ping"})
        assert a.receive_json()["type"] == "pong"
        b.send_json({"type": "ping"})
        assert b.receive_json()["type"] == "pong"  # no "read" / "typing" arrived before it
        # The free user's read receipt still goes through.
        a.send_json({"type": "message", "text": "yo", "client_id": "c2"})
        assert a.receive_json()["type"] == "ack"
        m2 = b.receive_json()
        b.send_json({"type": "read", "id": m2["id"]})
        assert a.receive_json() == {"type": "read", "match_id": m2["match_id"], "id": m2["id"]}
    finally:
        ca.__exit__(None, None, None)
        cb.__exit__(None, None, None)


def test_blocked_list_and_unblock(api):
    client, _ = api
    register(client, 1)
    register(client, 2)
    ca, a, _ = connect(client, 1)
    cb, b, _ = connect(client, 2)
    try:
        a.send_json({"type": "search"})
        a.receive_json()
        b.send_json({"type": "search"})
        b.receive_json()
        a.receive_json()
        a.send_json({"type": "block"})
        assert a.receive_json()["type"] == "blocked"
    finally:
        ca.__exit__(None, None, None)
        cb.__exit__(None, None, None)
    items = client.get("/api/me/blocked", headers=H(1)).json()["items"]
    assert len(items) == 1
    assert client.get("/api/me/blocked", headers=H(2)).json()["items"] == []
    # Someone else cannot remove my block.
    assert client.post(f"/api/me/blocked/{items[0]['id']}/remove", headers=H(2), json={}).status_code == 404
    assert client.post(f"/api/me/blocked/{items[0]['id']}/remove", headers=H(1), json={}).status_code == 200
    assert client.get("/api/me/blocked", headers=H(1)).json()["items"] == []


def test_admin_message_points_pin_payments_announcement(api):
    client, notifier = api
    register(client, 1)
    register(client, 3)
    register(client, ADMIN)
    uid = client.get("/api/profile", headers=H(1)).json()["user"]["id"]

    # Message to a user goes through the bot and is logged.
    r = client.post(f"/api/admin/users/{uid}/message", headers=H(ADMIN), json={"text": "Please follow the rules"})
    assert r.status_code == 200
    assert ("user", uid, "notify_admin_message") in notifier.calls
    assert client.post(f"/api/admin/users/{uid}/message", headers=H(ADMIN), json={"text": "  "}).status_code == 400
    assert client.post(f"/api/admin/users/{uid}/message", headers=H(1), json={"text": "x"}).status_code == 403

    # Points: added, removed, never below zero.
    r = client.post(f"/api/admin/users/{uid}/points", headers=H(ADMIN), json={"delta": 50})
    assert r.json()["user"]["points"] == 50
    r = client.post(f"/api/admin/users/{uid}/points", headers=H(ADMIN), json={"delta": -80})
    assert r.json()["user"]["points"] == 0
    assert client.post(f"/api/admin/users/{uid}/points", headers=H(ADMIN), json={"delta": 0}).status_code == 400

    # Pinned post goes to the top of the "new" feed.
    ids = []
    for text in ("First confession here", "Second confession here"):
        pid = client.post("/api/posts", headers=H(1), json={"kind": "confession", "text": text}).json()["post"]["id"]
        client.post(f"/api/admin/queue/post/{pid}", headers=H(ADMIN), json={"approve": True})
        ids.append(pid)
    feed = client.get("/api/feed?kind=confession", headers=H(3)).json()["items"]
    assert [p["id"] for p in feed] == [ids[1], ids[0]]
    assert client.post(f"/api/admin/posts/{ids[0]}/pin", headers=H(ADMIN), json={"pinned": True}).json()["pinned"]
    feed = client.get("/api/feed?kind=confession", headers=H(3)).json()["items"]
    assert feed[0]["id"] == ids[0] and feed[0]["pinned"] is True and feed[1]["pinned"] is False
    client.post(f"/api/admin/posts/{ids[0]}/pin", headers=H(ADMIN), json={"pinned": False})
    assert client.get("/api/feed?kind=confession", headers=H(3)).json()["items"][0]["id"] == ids[1]

    # Payments list (empty) and announcement banner.
    pay = client.get("/api/admin/payments", headers=H(ADMIN)).json()
    assert pay["items"] == [] and pay["count_30d"] == 0
    assert client.get("/api/announcement", headers=H(3)).json()["announcement"] is None
    r = client.post("/api/admin/announcement", headers=H(ADMIN),
                    json={"active": True, "texts": {"uz": "Yangilik!", "ru": "", "en": "News!"}})
    assert r.status_code == 200 and r.json()["announcement"]["version"] == 1
    assert client.get("/api/announcement", headers=H(3)).json()["announcement"] == {"version": 1, "text": "Yangilik!"}
    assert client.post("/api/admin/announcement", headers=H(ADMIN), json={"active": True, "texts": {}}).status_code == 400
    client.post("/api/admin/announcement", headers=H(ADMIN), json={"active": False, "texts": {"uz": "Yangilik!", "en": "News!"}})
    assert client.get("/api/announcement", headers=H(3)).json()["announcement"] is None
    logs = [l["action"] for l in client.get("/api/admin/logs", headers=H(ADMIN)).json()["items"]]
    assert {"message_user", "points_adjust", "post_pin", "post_unpin", "announcement"} <= set(logs)


def test_admin_users_and_ads(api):
    client, notifier = api
    u = register(client, 1)
    register(client, ADMIN)
    me = client.get("/api/admin/me", headers=H(ADMIN)).json()
    assert me["role"] == "admin" and "broadcast" in me["permissions"]
    stats = client.get("/api/admin/stats", headers=H(ADMIN)).json()
    assert stats["total_users"] == 2

    found = client.get(f"/api/admin/users?q=%23{u['id']}", headers=H(ADMIN)).json()["items"]
    assert found[0]["id"] == u["id"]
    detail = client.get(f"/api/admin/users/{u['id']}", headers=H(ADMIN)).json()["user"]
    assert detail["telegram_id"] == 1

    client.post(f"/api/admin/users/{u['id']}/premium", headers=H(ADMIN), json={"days": 30})
    assert client.get("/api/profile", headers=H(1)).json()["user"]["premium"] is True
    client.post(f"/api/admin/users/{u['id']}/role", headers=H(ADMIN), json={"role": "moderator"})
    mod = client.get("/api/admin/me", headers=H(1)).json()
    assert mod["role"] == "moderator" and "broadcast" not in mod["permissions"]
    assert client.get("/api/admin/broadcasts", headers=H(1)).status_code == 403

    ad = client.post("/api/admin/ads", headers=H(ADMIN), json={"title": "Coffee", "text": "Best coffee near campus", "url": "https://example.com"})
    assert ad.status_code == 200
    bad = client.post("/api/admin/ads", headers=H(ADMIN), json={"title": "X1", "text": "Text", "url": "http://insecure"})
    assert bad.json()["detail"] == "ad_url"
    register(client, 3)
    feed = client.get("/api/feed?kind=confession", headers=H(3)).json()
    assert feed["ad"]["title"] == "Coffee"
    # Premium users never see ads.
    assert client.get("/api/feed?kind=confession", headers=H(1)).json()["ad"] is None
    click = client.post(f"/api/ads/{feed['ad']['id']}/click", headers=H(3), json={}).json()
    assert click["url"] == "https://example.com"

    ban = client.post(f"/api/admin/users/{u['id']}/ban", headers=H(ADMIN), json={"duration": "1d", "reason": "test"})
    assert ban.json()["user"]["banned"] is True
    assert ("banned", u["id"]) in notifier.calls
    assert client.get("/api/feed?kind=confession", headers=H(1)).status_code == 403
    logs = client.get("/api/admin/logs", headers=H(ADMIN)).json()["items"]
    assert {"ban", "premium_grant", "set_role", "ad_create"} <= {log["action"] for log in logs}


def test_trending_pulse_and_top_sort(api):
    client, _ = api
    register(client, 1)
    register(client, 2)
    register(client, ADMIN)
    ids = []
    for text in ("First confession here", "Second confession here", "Third confession here"):
        pid = client.post("/api/posts", headers=H(1), json={"kind": "confession", "text": text}).json()["post"]["id"]
        client.post(f"/api/admin/queue/post/{pid}", headers=H(ADMIN), json={"approve": True})
        ids.append(pid)
    # Nothing liked yet: trending only shows posts people reacted to.
    assert client.get("/api/trending", headers=H(2)).json()["items"] == []
    client.post(f"/api/posts/{ids[0]}/like", headers=H(2), json={})
    client.post(f"/api/posts/{ids[0]}/like", headers=H(ADMIN), json={})
    client.post(f"/api/posts/{ids[1]}/comments", headers=H(2), json={"text": "Nice one"})
    client.post(f"/api/posts/{ids[2]}/like", headers=H(2), json={})

    top = [p["id"] for p in client.get("/api/feed?kind=confession&sort=top", headers=H(2)).json()["items"]]
    assert top[0] == ids[0] or top[0] == ids[1]  # 2 likes vs 1 comment (= 2 points): both score 2
    assert top[-1] == ids[2]
    new = [p["id"] for p in client.get("/api/feed?kind=confession&sort=new", headers=H(2)).json()["items"]]
    assert new == list(reversed(ids))
    assert client.get("/api/feed?kind=confession&sort=bogus", headers=H(2)).status_code == 400
    trending = client.get("/api/trending", headers=H(2)).json()["items"]
    assert {p["id"] for p in trending} == set(ids) and "author_id" not in trending[0]

    pulse = client.get("/api/pulse", headers=H(2)).json()
    assert pulse["posts_today"] == 3 and pulse["comments_today"] == 1 and pulse["chats_today"] == 0
    assert set(pulse) == {"posts_today", "comments_today", "chats_today", "online"}


def test_admin_trends_counts_and_user_history(api):
    client, _ = api
    u = register(client, 1)
    register(client, 2)
    register(client, ADMIN)
    published = client.post("/api/posts", headers=H(1), json={"kind": "confession", "text": "Published one"}).json()["post"]["id"]
    client.post(f"/api/admin/queue/post/{published}", headers=H(ADMIN), json={"approve": True})
    # Only published content can be reported (pending posts are not public yet).
    client.post("/api/report", headers=H(2), json={"target_type": "post", "target_id": published, "reason": "spam"})
    pid = client.post("/api/posts", headers=H(1), json={"kind": "question", "text": "Where is the library?"}).json()["post"]["id"]

    assert client.get("/api/admin/counts", headers=H(2)).status_code == 403
    # v21 adds the campus queues (new Student Voice cases, proposed events)
    assert client.get("/api/admin/counts", headers=H(ADMIN)).json() == {"pending": 1, "reports": 1, "support": 0, "voice": 0, "events": 0,
                                                                             "quests": 0}  # v23: admins see quest screenshots

    t = client.get("/api/admin/trends", headers=H(ADMIN)).json()
    assert len(t["days"]) == 14 and set(t["series"]) == {"users", "posts", "chats", "reports"}
    assert t["series"]["users"][-1] == 3 and t["series"]["posts"][-1] == 2 and t["series"]["reports"][-1] == 1
    assert all(len(v) == 14 for v in t["series"].values())

    # Rejecting with a reason: the author sees it in "my content".
    client.post(f"/api/admin/queue/post/{pid}", headers=H(ADMIN), json={"approve": False, "reason": "Wrong section"})
    mine = client.get("/api/my/content", headers=H(1)).json()["posts"][0]
    assert mine["status"] == "rejected" and mine["reject_reason"] == "Wrong section"

    detail = client.get(f"/api/admin/users/{u['id']}", headers=H(ADMIN)).json()["user"]
    assert detail["recent_posts"][0]["id"] == pid and detail["recent_posts"][0]["status"] == "rejected"
    assert detail["recent_reports"][0]["reason"] == "spam"
