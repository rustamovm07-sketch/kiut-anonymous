"""Mini App API + WebSocket chat, end to end (dev auth, real SQLite, no Telegram)."""

from __future__ import annotations

import asyncio
import base64

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import NullPool

from app.core.config import Settings
from app.core.security import MemoryRateLimiter
from app.database.base import create_engine, create_session_factory
from app.database.models import Base
from app.webapp.hub import ChatHub
from app.webapp.server import create_app, make_authenticator


def H(uid: int) -> dict:
    return {"Authorization": f"dev {uid}"}


def png_b64(size=(40, 30), color=(120, 60, 200)) -> str:
    """A real (decodable) PNG photo, base64."""
    import io

    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode()


def make_web(tmp_path, notifier=None, **overrides):
    url = f"sqlite+aiosqlite:///{(tmp_path / 'web.db').as_posix()}"
    params = dict(
        bot_token="123456:TEST-TOKEN",
        database_url=url,
        webapp_dev_mode=True,
        rate_limit_messages=200,
        # The classic tests check the queue on its own and plain (non-Premium) accounts.
        open_search=False,
        welcome_premium_days=0,
        # v8 streak events would interleave with the exact message order these tests read.
        chat_streaks=False,
        # The classic tests check the moderation queue (v8 default: published at once).
        post_premoderation=True,
        media_dir=str(tmp_path / "media"),
    )
    params.update(overrides)
    settings = Settings(**params)
    engine = create_engine(url, poolclass=NullPool)

    async def create_tables():
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

    asyncio.run(create_tables())
    sf = create_session_factory(engine)
    limiter = MemoryRateLimiter()
    hub = ChatHub(sf, settings, limiter, make_authenticator(settings))
    app = create_app(settings, sf, hub, limiter, notifier)
    return app, hub


def _settle():
    """The hub finishes the database work of the last WebSocket message (counters, history,
    streaks) after its reply: closing the test client in the middle of that can hang its
    shutdown on a half-closed SQLite connection. A real server is not affected."""
    import time

    time.sleep(0.3)


@pytest.fixture
def web(tmp_path):
    app, hub = make_web(tmp_path)
    with TestClient(app) as client:
        yield client, hub
        _settle()


@pytest.fixture
def web_open(tmp_path):
    """v6 defaults: open search on, welcome Premium off (so limits stay the free ones)."""
    app, hub = make_web(tmp_path, open_search=True, free_active_chats=2)
    with TestClient(app) as client:
        yield client, hub
        _settle()


def register(client: TestClient, uid: int, lang: str = "uz") -> dict:
    assert client.post("/api/bootstrap", headers=H(uid), json={}).status_code == 200
    assert client.post("/api/language", headers=H(uid), json={"lang": lang}).status_code == 200
    r = client.post("/api/accept-terms", headers=H(uid), json={})
    assert r.status_code == 200 and r.json()["user"]["registered"]
    return r.json()["user"]


def connect(client: TestClient, uid: int):
    ws = client.websocket_connect("/ws")
    sock = ws.__enter__()
    sock.send_json({"type": "auth", "auth": f"dev {uid}"})
    ready = sock.receive_json()
    assert ready["type"] == "ready", ready
    return ws, sock, ready


def close(*ctxs):
    for ctx in ctxs:
        try:
            ctx.__exit__(None, None, None)
        except Exception:
            pass


def pair(client):
    register(client, 1)
    register(client, 2, "en")
    ca, a, _ = connect(client, 1)
    cb, b, _ = connect(client, 2)
    a.send_json({"type": "search"})
    assert a.receive_json()["type"] == "searching"
    b.send_json({"type": "search"})
    mb = b.receive_json()
    ma = a.receive_json()
    assert mb["type"] == ma["type"] == "matched"
    assert ma["match_id"] == mb["match_id"] and ma["partner_online"] and mb["partner_online"]
    assert ma["open"] is True and mb["open"] is True
    return ca, a, cb, b, ma["match_id"]


def test_onboarding_and_security_headers(web):
    client, _ = web
    assert client.post("/api/bootstrap", json={}).status_code == 401
    assert client.post("/api/bootstrap", headers={"Authorization": "tma hash=fake"}, json={}).status_code == 401

    data = client.post("/api/bootstrap", headers=H(7), json={}).json()
    # No language step: new users start in English and switch later in Settings.
    assert data["user"]["language"] == "en" and data["lang"] == "en" and not data["user"]["registered"]
    assert data["strings"]["app_start_chat"] == "Start a chat"
    assert "app_start_chat" in data["strings"] and data["banned"] is None
    assert not any(k.startswith("admin_") for k in data["strings"])
    assert data["config"]["free_chats"] == 5 and data["config"]["voice_seconds"] == 60

    assert client.post("/api/language", headers=H(7), json={"lang": "fr"}).status_code == 422
    r = client.post("/api/language", headers=H(7), json={"lang": "ru"})
    assert r.json()["strings"]["app_start_chat"] == "Начать чат"
    assert client.post("/api/accept-terms", headers=H(7), json={}).json()["user"]["registered"]
    assert client.get("/api/profile", headers=H(7)).json()["user"]["chats"] == 0

    page = client.get("/")
    assert page.status_code == 200
    assert "frame-ancestors" in page.headers["content-security-policy"]
    assert "media-src" in page.headers["content-security-policy"]
    assert "microphone=(self)" in page.headers["permissions-policy"]
    assert page.headers["x-content-type-options"] == "nosniff"
    for name in ("app.js", "v6.js", "v6.css"):
        assert client.get("/static/" + name).status_code == 200


def test_ws_rejects_bad_auth_and_unregistered(web):
    client, _ = web
    with client.websocket_connect("/ws") as ws:
        ws.send_json({"type": "auth", "auth": "tma user=1&hash=abc"})
        assert ws.receive_json() == {"type": "error", "code": "auth"}
    client.post("/api/bootstrap", headers=H(9), json={})
    with client.websocket_connect("/ws") as ws:
        ws.send_json({"type": "auth", "auth": "dev 9"})
        assert ws.receive_json()["code"] == "not_registered"


def test_full_chat(web):
    client, hub = web
    ca, a, cb, b, match_id = pair(client)
    assert hub.online_count() == 2

    a.send_json({"type": "message", "kind": "text", "text": "  salom!  ", "client_id": "c1"})
    msg = b.receive_json()
    assert msg["type"] == "message" and msg["text"] == "salom!" and msg["kind"] == "text" and msg["match_id"] == match_id
    ack = a.receive_json()
    assert ack == {"type": "ack", "match_id": match_id, "client_id": "c1", "id": msg["id"], "ts": msg["ts"]}

    b.send_json({"type": "read", "id": msg["id"]})
    assert a.receive_json() == {"type": "read", "match_id": match_id, "id": msg["id"]}
    a.send_json({"type": "typing", "match_id": match_id})
    assert b.receive_json() == {"type": "typing", "match_id": match_id}

    # Links and oversized text are refused and never reach the partner.
    a.send_json({"type": "message", "kind": "text", "text": "join t.me/spam", "client_id": "c2"})
    assert a.receive_json() == {"type": "error", "code": "links_blocked", "client_id": "c2", "match_id": match_id}
    a.send_json({"type": "message", "kind": "text", "text": "x" * 2001, "client_id": "c3"})
    assert a.receive_json()["code"] == "too_long"

    # Fake images (SVG/script, a bare PNG signature) are refused; a real photo is re-encoded,
    # stored (v9 chat history) and relayed as a URL.
    a.send_json({"type": "message", "kind": "image", "image": base64.b64encode(b"<svg onload=x>").decode(), "client_id": "c4"})
    assert a.receive_json()["code"] == "image_failed"
    fake = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"0" * 64).decode()
    a.send_json({"type": "message", "kind": "image", "image": fake, "client_id": "c4b"})
    assert a.receive_json()["code"] == "image_failed"
    a.send_json({"type": "message", "kind": "image", "image": png_b64(), "client_id": "c5"})
    img = b.receive_json()
    assert img["kind"] == "image" and img["image"].startswith("/media/chat/") and img["image"].endswith(".jpg")
    ack = a.receive_json()
    assert ack["type"] == "ack" and ack["image"] == img["image"]
    served = client.get(img["image"])
    assert served.status_code == 200 and served.headers["content-type"] == "image/jpeg" and served.content[:2] == b"\xff\xd8"

    # Stop: both sides are told, the right way round.
    a.send_json({"type": "stop", "match_id": match_id})
    assert a.receive_json() == {"type": "ended", "by": "you", "match_id": match_id}
    assert b.receive_json() == {"type": "ended", "by": "partner", "match_id": match_id}

    # Messages after the chat ended are rejected.
    a.send_json({"type": "message", "kind": "text", "text": "hello?", "client_id": "c6", "match_id": match_id})
    assert a.receive_json()["code"] == "not_in_chat"

    # Report after the chat: created once, duplicate the second time.
    b.send_json({"type": "report", "reason": "abuse", "match_id": match_id})
    assert b.receive_json()["status"] == "created"
    b.send_json({"type": "report", "reason": "abuse", "match_id": match_id})
    assert b.receive_json()["status"] == "duplicate"
    b.send_json({"type": "report", "reason": "<script>", "match_id": match_id})
    assert b.receive_json()["status"] == "invalid"

    # Reported/blocked users are never matched again.
    a.send_json({"type": "search"})
    assert a.receive_json()["type"] == "searching"
    b.send_json({"type": "search"})
    assert b.receive_json()["type"] == "searching"

    profile = client.get("/api/profile", headers=H(1)).json()["user"]
    assert profile["chats"] == 1 and profile["messages"] == 2
    close(ca, cb)


def test_several_chats_at_once(web):
    """v6: one person talks to several people; every event says which chat it belongs to."""
    client, hub = web
    ca, a, cb, b, m1 = pair(client)
    register(client, 3)
    cc, c, _ = connect(client, 3)
    # a looks for one more partner while chatting with b
    a.send_json({"type": "search"})
    assert a.receive_json()["type"] == "searching"
    c.send_json({"type": "search"})
    mc = c.receive_json()
    ma = a.receive_json()
    assert mc["type"] == ma["type"] == "matched" and ma["match_id"] == mc["match_id"] != m1
    m2 = ma["match_id"]
    assert set(hub.chats_of(client.get("/api/profile", headers=H(1)).json()["user"]["id"])) == {m1, m2}

    # Without a match_id the server cannot guess which chat is meant.
    a.send_json({"type": "message", "kind": "text", "text": "which one?", "client_id": "q"})
    assert a.receive_json() == {"type": "error", "code": "not_in_chat", "client_id": "q", "match_id": None}
    a.send_json({"type": "message", "kind": "text", "text": "hi C", "client_id": "x1", "match_id": m2})
    assert c.receive_json()["text"] == "hi C"
    assert a.receive_json()["match_id"] == m2
    a.send_json({"type": "message", "kind": "text", "text": "hi B", "client_id": "x2", "match_id": m1})
    assert b.receive_json()["text"] == "hi B"
    assert a.receive_json()["match_id"] == m1

    # Ending one chat keeps the other.
    a.send_json({"type": "stop", "match_id": m1})
    assert a.receive_json() == {"type": "ended", "by": "you", "match_id": m1}
    assert b.receive_json() == {"type": "ended", "by": "partner", "match_id": m1}
    c.send_json({"type": "message", "kind": "text", "text": "still here", "client_id": "y"})
    assert a.receive_json()["text"] == "still here"
    close(ca, cb, cc)


def test_chat_limit(tmp_path):
    app, _ = make_web(tmp_path, free_active_chats=1)
    with TestClient(app) as client:
        ca, a, cb, b, _ = pair(client)
        a.send_json({"type": "search"})
        msg = a.receive_json()
        assert msg["type"] == "limit" and msg["kind"] == "chats" and msg["limit"] == 1
        assert client.get("/api/me/limits", headers=H(1)).json()["chats_limit"] == 1
        close(ca, cb)


def test_next_and_block(web):
    client, _ = web
    ca, a, cb, b, match_id = pair(client)
    a.send_json({"type": "next", "match_id": match_id})
    assert b.receive_json() == {"type": "ended", "by": "partner", "match_id": match_id}
    assert a.receive_json()["type"] == "searching"  # not re-matched with b

    a.send_json({"type": "block", "match_id": match_id})
    assert a.receive_json() == {"type": "blocked", "created": True, "match_id": match_id}
    a.send_json({"type": "block", "match_id": 999})
    assert a.receive_json()["code"] == "report_invalid"
    close(ca, cb)


def test_chat_survives_closing_the_app(web):
    """v6: closing the Mini App never ends a chat; the partner can keep writing."""
    client, hub = web
    ca, a, cb, b, match_id = pair(client)
    close(ca)  # A closes the Mini App
    assert b.receive_json() == {"type": "partner_status", "match_id": match_id, "online": False}
    b.send_json({"type": "message", "kind": "text", "text": "are you there?", "client_id": "x"})
    assert b.receive_json()["type"] == "ack"
    ca, a, ready = connect(client, 1)
    assert ready["state"] == "idle"
    assert [c["match_id"] for c in ready["chats"]] == [match_id]
    assert ready["chats"][0]["partner_online"] is True
    assert [m["text"] for m in ready["pending"]] == ["are you there?"]
    assert b.receive_json() == {"type": "partner_status", "match_id": match_id, "online": True}
    close(ca, cb)


def test_voice_message(web):
    client, _ = web
    ca, a, cb, b, match_id = pair(client)
    ogg = b"OggS" + b"\x00" * 400
    audio = base64.b64encode(ogg).decode()
    a.send_json({"type": "message", "kind": "voice", "audio": audio, "duration": 3.2, "client_id": "v1"})
    got = b.receive_json()
    # v9: stored as a file for the chat history (mp3 when ffmpeg is installed, else the original ogg)
    assert got["kind"] == "voice" and got["duration"] == 3.2 and got["audio"].startswith("/media/chat/")
    ack = a.receive_json()
    assert ack["type"] == "ack" and ack["audio"] == got["audio"]
    served = client.get(got["audio"])
    assert served.status_code == 200 and served.headers["content-type"].startswith("audio/")
    # too long for the free plan (60 s)
    a.send_json({"type": "message", "kind": "voice", "audio": audio, "duration": 120, "client_id": "v2"})
    assert a.receive_json()["code"] == "voice_too_long"
    # not audio at all
    a.send_json({"type": "message", "kind": "voice", "audio": base64.b64encode(b"<html>").decode(), "duration": 2, "client_id": "v3"})
    assert a.receive_json()["code"] == "voice_failed"
    close(ca, cb)


def test_edit_for_everyone(web):
    client, _ = web
    ca, a, cb, b, match_id = pair(client)
    a.send_json({"type": "message", "kind": "text", "text": "helo", "client_id": "e1"})
    msg = b.receive_json()
    a.receive_json()
    a.send_json({"type": "edit", "id": msg["id"], "text": "hello"})
    assert b.receive_json() == {"type": "edit", "match_id": match_id, "id": msg["id"], "text": "hello"}
    assert a.receive_json() == {"type": "edited", "match_id": match_id, "id": msg["id"], "text": "hello"}
    # someone else's message cannot be edited
    b.send_json({"type": "edit", "id": msg["id"], "text": "hacked"})
    assert b.receive_json()["code"] == "cannot_edit"
    close(ca, cb)


def test_open_search_finds_people_who_are_not_searching(web_open):
    """v6: nobody else is searching - the search opens a chat with someone who joined the bot."""
    client, hub = web_open
    register(client, 1)
    register(client, 2)
    cb, b, _ = connect(client, 2)  # online but not searching
    ca, a, _ = connect(client, 1)
    a.send_json({"type": "search"})
    ma = a.receive_json()
    mb = b.receive_json()
    assert ma["type"] == mb["type"] == "matched" and ma["match_id"] == mb["match_id"]
    assert ma["open"] is True
    assert mb["open"] is False and mb["incoming"] is True  # b sees it in the chat list
    a.send_json({"type": "message", "kind": "text", "text": "hey", "client_id": "o1"})
    assert b.receive_json()["text"] == "hey"
    close(ca, cb)


def test_open_search_reaches_offline_people_and_respects_opt_out(web_open):
    client, hub = web_open
    register(client, 1)
    register(client, 2)
    register(client, 3)
    # 3 does not want chats started by strangers
    assert client.put("/api/me/profile", headers=H(3), json={"open_chats": False}).json()["profile"]["open_chats"] is False
    ca, a, _ = connect(client, 1)
    a.send_json({"type": "search"})
    ma = a.receive_json()
    assert ma["type"] == "matched"
    partner_card = ma["partner"]
    assert partner_card is not None
    user2 = client.get("/api/profile", headers=H(2)).json()["user"]["id"]
    assert hub.chats_of(user2) == {ma["match_id"]: client.get("/api/profile", headers=H(1)).json()["user"]["id"]}
    # 2 opens the app later: the chat is waiting in the list
    cb, b, ready = connect(client, 2)
    assert [c["match_id"] for c in ready["chats"]] == [ma["match_id"]]
    close(ca, cb)


def test_welcome_premium_once(tmp_path):
    app, _ = make_web(tmp_path, welcome_premium_days=7)
    with TestClient(app) as client:
        client.post("/api/bootstrap", headers=H(5), json={})
        r = client.post("/api/accept-terms", headers=H(5), json={}).json()
        assert r["welcome_days"] == 7 and r["user"]["premium"] is True
        # accepting again never adds more days
        again = client.post("/api/accept-terms", headers=H(5), json={}).json()
        assert again["welcome_days"] == 0
        # a deleted and re-created account does not get the gift twice
        assert client.post("/api/delete", headers=H(5), json={}).status_code == 200
        client.post("/api/bootstrap", headers=H(5), json={})
        third = client.post("/api/accept-terms", headers=H(5), json={}).json()
        assert third["welcome_days"] == 0 and third["user"]["premium"] is False


def test_delete_and_ban_end_the_chat(web):
    client, hub = web
    ca, a, cb, b, match_id = pair(client)
    assert client.post("/api/delete", headers=H(1), json={}).json() == {"ok": True}
    assert b.receive_json() == {"type": "ended", "by": "partner", "match_id": match_id}
    assert a.receive_json() == {"type": "deleted"}
    assert client.post("/api/bootstrap", headers=H(1), json={}).json()["user"]["registered"] is False

    register(client, 3)
    cc, c, _ = connect(client, 3)
    b.send_json({"type": "search"})
    assert b.receive_json()["type"] == "searching"
    c.send_json({"type": "search"})
    match2 = c.receive_json()["match_id"]
    assert b.receive_json()["match_id"] == match2

    user_c = client.get("/api/profile", headers=H(3)).json()["user"]["id"]
    client.portal.call(hub.on_user_removed, user_c, True)
    assert b.receive_json() == {"type": "ended", "by": "partner", "match_id": match2}
    assert c.receive_json() == {"type": "banned"}
    close(ca, cb, cc)
