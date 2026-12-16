"""v24.3: the live voice room, gifts in bulk, clearer voice messages, free Mafia games pay nothing."""

from __future__ import annotations

import json
import random
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.services.errors import ServiceError
from tests.test_webapp import H, make_web, register

ROOT = Path(__file__).resolve().parents[1]
LOCALES = {lang: json.loads((ROOT / "app/localization/locales" / f"{lang}.json").read_text(encoding="utf-8"))
           for lang in ("uz", "ru", "en")}
ADMIN = 777


@pytest.mark.asyncio
async def test_gifts_in_bulk(session_factory):
    from sqlalchemy import func, select

    from app.database.models import Gift
    from app.services import luxe_service
    from tests.conftest import make_user

    code = next(c for c, (price, premium) in luxe_service.GIFTS.items() if price and not premium)
    async with session_factory() as s:
        a = await make_user(s, points=10_000)
        b = await make_user(s)
        b_id = b.id
        price = luxe_service.points_price(a, code)
        for bad in (0, 100, True, "5"):
            with pytest.raises(ServiceError) as e:
                await luxe_service.send_gift(s, a, b.id, code, False, bad)
            assert e.value.code == "invalid"
        await luxe_service.send_gift(s, a, b.id, code, False, 5)
        assert a.points == 10_000 - price * 5
        assert await s.scalar(select(func.count(Gift.id)).where(Gift.to_id == b.id)) == 5
        poor = await make_user(s, points=price * 2)
        with pytest.raises(ServiceError) as e:  # the whole price or nothing
            await luxe_service.send_gift(s, poor, b.id, code, False, 3)
        assert e.value.code == "not_enough_points"
        await s.refresh(poor)
        assert poor.points == price * 2
        assert (await luxe_service.gift_shelf(s, b_id))["counts"][code] == 5


def _state(sock) -> dict:
    while True:
        msg = sock.receive()
        if msg.get("text"):
            data = json.loads(msg["text"])
            if data.get("type") == "v_state":
                return data


def test_voice_room_stage_relay_and_kick(tmp_path):
    app, _ = make_web(tmp_path, admin_ids=str(ADMIN))
    with TestClient(app) as client:
        for tg in (ADMIN, 71, 72):
            register(client, tg)
        assert client.get("/api/voiceroom", headers=H(71)).json()["count"] == 0
        ca = client.websocket_connect("/ws/voice")
        a = ca.__enter__()
        a.send_text(json.dumps({"type": "auth", "auth": "dev 71"}))
        st = _state(a)
        assert st["count"] == 1 and st["me"]["slot"] is None and "uid" not in json.dumps(st)
        cb = client.websocket_connect("/ws/voice")
        b = cb.__enter__()
        b.send_text(json.dumps({"type": "auth", "auth": "dev 72"}))
        assert _state(b)["count"] == 2
        _state(a)
        # A takes the microphone: place 1
        a.send_text(json.dumps({"type": "mic", "on": True}))
        assert _state(a)["me"]["slot"] == 1
        assert _state(b)["speakers"][0]["slot"] == 1
        assert client.get("/api/voiceroom", headers=H(71)).json()["speakers"] == 1
        # A's sound goes to B with the place number first; a too big piece is dropped
        a.send_bytes(b"\xff" * 2000)
        a.send_bytes(b"\x10" * 320)
        got = b.receive_bytes()
        assert got[0] == 1 and got[1:] == b"\x10" * 320
        # a listener cannot send sound
        b.send_bytes(b"\x20" * 320)
        a.send_text(json.dumps({"type": "ping"}))
        msg = json.loads(a.receive_text())
        assert msg["type"] == "pong"  # nothing from B came before the pong
        # a moderator takes B out: B cannot come back for a while
        cc = client.websocket_connect("/ws/voice")
        c = cc.__enter__()
        c.send_text(json.dumps({"type": "auth", "auth": f"dev {ADMIN}"}))
        st = _state(c)
        assert st["me"]["staff"] is True
        target = next(p["cid"] for p in st["listeners"] if not p["staff"])
        c.send_text(json.dumps({"type": "kick", "cid": target}))
        seen = []
        while True:
            msg = b.receive()
            if msg["type"] == "websocket.close":
                break
            if msg.get("text"):
                seen.append(json.loads(msg["text"]).get("code"))
        assert "v_kicked" in seen and msg["code"] == 4004
        cb2 = client.websocket_connect("/ws/voice")
        b2 = cb2.__enter__()
        b2.send_text(json.dumps({"type": "auth", "auth": "dev 72"}))
        assert json.loads(b2.receive_text())["code"] == "v_kicked"
        for ctx in (ca, cb, cc, cb2):
            try:
                ctx.__exit__(None, None, None)
            except Exception:
                pass


def test_voice_room_needs_a_real_login(tmp_path):
    app, _ = make_web(tmp_path)
    with TestClient(app) as client:
        with client.websocket_connect("/ws/voice") as s:
            s.send_text(json.dumps({"type": "auth", "auth": "tma bad"}))
            assert json.loads(s.receive_text())["code"] == "auth"


def test_free_mafia_games_pay_nothing(tmp_path):
    from app.services.mafia_service import APP

    app, _ = make_web(tmp_path)
    with TestClient(app) as client:
        for tg in (81, 82, 83, 84):
            register(client, tg)
        before = {tg: client.get("/api/me/rewards", headers=H(tg)).json()["points"] for tg in (81, 82, 83, 84)}
        engine = app.state.mafia
        engine.rng = random.Random(2)
        for tg in (81, 82, 83, 84):
            client.post("/api/mafia/play", headers=H(tg), json={})
        st = client.get("/api/mafia", headers=H(81)).json()
        assert st["game"]["community"] and "free_points" not in st["game"]
        room = engine.rooms[APP]
        import asyncio

        async def finish():
            await engine.start(APP)
            don = room.game.alive_with("don")[0]
            await engine.kick(APP, don.seat)  # the town wins at once

        client.portal.call(finish)
        end = client.get("/api/mafia", headers=H(81)).json()
        assert end["result"]["winner"] == "town" and end["result"]["paid"] is None
        after = {tg: client.get("/api/me/rewards", headers=H(tg)).json()["points"] for tg in (81, 82, 83, 84)}
        assert after == before
        assert asyncio  # (imported for the helper above)


def test_voice_quality_and_texts():
    from app.webapp import hub

    assert hub.VOICE_BITRATE == "128k" and "afftdn" in hub.VOICE_FILTER and "loudnorm" in hub.VOICE_FILTER
    app_js = (ROOT / "app/webapp/static/app.js").read_text(encoding="utf-8")
    assert "audioBitsPerSecond: 128000" in app_js
    keys = [k for k in LOCALES["uz"] if k.startswith(("app_vc_", "app_err_v_", "app_gift_qty"))] + ["btn_voice_room", "notify_whats_new_v24.3"]
    for key in keys:
        uz = LOCALES["uz"][key]
        assert "'" not in uz, key
        for lang in ("ru", "en"):
            assert set(re.findall(r"{(\w+)}", LOCALES[lang][key])) == set(re.findall(r"{(\w+)}", uz)), (lang, key)
    html = (ROOT / "app/webapp/static/index.html").read_text(encoding="utf-8")
    assert 'id="home-voice"' in html and "voice.js?v=" in html and len(set(re.findall(r"\?v=(\d+)", html))) == 1
    js = (ROOT / "app/webapp/static/voice.js").read_text(encoding="utf-8")
    assert "/ws/voice" in js and "voice-worklet.js" in js


@pytest.mark.asyncio
async def test_ask_link_made_twice_at_once(session_factory):
    """Production: the app asks for the link twice on start -> one link, no error, the person stays usable."""
    from app.services import ask_service
    from tests.conftest import make_user

    async with session_factory() as s:
        owner = await make_user(s)
    async with session_factory() as s1, session_factory() as s2:
        u1 = await s1.get(type(owner), owner.id)
        u2 = await s2.get(type(owner), owner.id)
        first = await ask_service.link_of(s1, u1)
        real_get, calls = s2.get, []

        async def late_get(*a, **kw):  # its first look happened before the other request saved the link
            calls.append(1)
            return None if len(calls) == 1 else await real_get(*a, **kw)

        s2.get = late_get
        second = await ask_service.link_of(s2, u2)
        assert len(calls) == 2
        assert first.token == second.token and u2.id == owner.id
