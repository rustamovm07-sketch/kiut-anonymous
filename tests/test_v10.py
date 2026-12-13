"""v10: the memory game ("find the pair"), designs (minimal for all, others for Premium),
admin chat control (chats of a person, log, live view, notes, end) and the new texts."""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.services import luxe_service
from app.webapp import hub as hub_mod
from tests.test_webapp import H, close, connect, make_web, pair, register

ROOT = Path(__file__).resolve().parents[1]
LOCALES = {lang: json.loads((ROOT / "app/localization/locales" / f"{lang}.json").read_text(encoding="utf-8"))
           for lang in ("uz", "ru", "en")}
ADMIN = 900


def recv(sock, kind, limit=15):
    for _ in range(limit):
        msg = sock.receive_json()
        if msg.get("type") == kind:
            return msg
    raise AssertionError(kind)


def board(sock):
    return recv(sock, "board")


def start_memory(a, b, **extra):
    a.send_json({"type": "game", "game": "memory", **extra})
    mine, theirs = recv(a, "game"), recv(b, "game")
    assert mine["id"] == theirs["id"] and mine["by"] == "you"
    return mine


def pairs_of(deck):
    where: dict[str, list[int]] = {}
    for i, e in enumerate(deck):
        where.setdefault(e, []).append(i)
    return list(where.values())


def flip(sock, gid, index):
    sock.send_json({"type": "board_move", "id": gid, "value": index})


# ------------------------------------------------------------ memory game

def test_memory_duel(tmp_path, monkeypatch):
    monkeypatch.setattr(hub_mod, "MEMORY_PEEK", 0.05)
    app, hub = make_web(tmp_path)
    with TestClient(app) as client:
        ca, a, cb, b, match_id = pair(client)
        card = start_memory(a, b, mode="duel", theme="fruit")
        gid = card["id"]
        assert (card["mode"], card["theme"], card["size"]) == ("duel", "fruit", 16)
        deck = hub._boards[gid]["deck"]
        assert len(deck) == 16 and all(e in hub_mod.MEMORY_THEMES["fruit"] for e in deck)
        groups = pairs_of(deck)
        assert len(groups) == 8 and all(len(g) == 2 for g in groups)

        flip(b, gid, 0)  # not b's turn: ignored
        flip(a, gid, groups[0][0])
        va, vb = board(a), board(b)
        assert va["cards"][groups[0][0]] == {"e": deck[groups[0][0]], "open": True} == vb["cards"][groups[0][0]]
        # cards that are face down never leave the server
        assert sum(c is None for c in va["cards"]) == 15 and va["turn"] == "you" and vb["turn"] == "partner"
        flip(a, gid, groups[0][0])  # the same card again: ignored
        flip(a, gid, groups[0][1])
        va, vb = board(a), board(b)
        assert va["cards"][groups[0][1]]["by"] == "you" and vb["cards"][groups[0][1]]["by"] == "partner"
        assert va["scores"] == {"you": 1, "partner": 0} and vb["scores"] == {"you": 0, "partner": 1}
        assert va["turn"] == "you"  # a pair earns one more go

        # a miss: both cards stay up for a moment, then turn back and the partner goes
        flip(a, gid, groups[1][0])
        board(a), board(b)
        flip(a, gid, groups[2][0])
        va, vb = board(a), board(b)
        assert va["busy"] and va["cards"][groups[2][0]]["open"]
        flip(b, gid, groups[3][0])  # busy: ignored
        va, vb = board(a), board(b)
        assert not va["busy"] and va["cards"][groups[2][0]] is None and va["turn"] == "partner" and vb["turn"] == "you"
        assert va["attempts"] == 2

        for g in groups[1:]:
            flip(b, gid, g[0])
            board(a), board(b)
            flip(b, gid, g[1])
            va, vb = board(a), board(b)
        assert vb["result"] == "win" and va["result"] == "lose"
        assert vb["scores"] == {"you": 7, "partner": 1} and vb["pairs"] == 8
        assert gid not in hub._boards
        flip(a, gid, 0)
        assert board(a)["state"] == "expired"
        time.sleep(0.3)
        close(ca, cb)


def test_memory_together(tmp_path):
    app, hub = make_web(tmp_path)
    with TestClient(app) as client:
        ca, a, cb, b, match_id = pair(client)
        card = start_memory(a, b, mode="coop", theme="bogus")
        gid = card["id"]
        assert card["mode"] == "coop" and card["theme"] in hub_mod.MEMORY_THEMES  # bad theme -> a random one
        groups = pairs_of(hub._boards[gid]["deck"])
        first, second = a, b
        for g in groups:
            flip(first, gid, g[0])
            va, vb = board(a), board(b)
            # together: one card each; the other person turns the second card
            assert (va["turn"] == "you") == (second is a)
            flip(first, gid, g[1])  # not first's card now: ignored
            flip(second, gid, g[1])
            va, vb = board(a), board(b)
            assert va["cards"][g[1]]["by"] == vb["cards"][g[1]]["by"] == "team"
            first, second = second, first  # whoever found the pair starts the next one
        assert va["result"] == vb["result"] == "team" and va["attempts"] == 8 and va["pairs"] == 8
        time.sleep(0.3)
        close(ca, cb)


# ------------------------------------------------------------ designs

def test_designs_premium_and_admin_lock(tmp_path):
    app, hub = make_web(tmp_path, admin_ids=str(ADMIN))
    with TestClient(app) as client:
        u = register(client, 1)
        register(client, 2)
        register(client, ADMIN)
        boot = client.post("/api/bootstrap", headers=H(1), json={}).json()
        assert boot["design"]["design"] == "minimal" and boot["design"]["designs"] == ["minimal", "glass", "amoled"]
        # other designs are Premium
        r = client.post("/api/me/design", headers=H(1), json={"design": "glass"})
        assert r.status_code == 402 and r.json()["detail"] == "premium_required"
        assert client.post("/api/me/design", headers=H(1), json={"design": "neon"}).status_code == 400
        assert client.post("/api/me/design", headers=H(1), json={"design": "minimal"}).status_code == 200
        assert client.post(f"/api/admin/users/{u['id']}/premium", headers=H(ADMIN), json={"days": 30}).status_code == 200
        r = client.post("/api/me/design", headers=H(1), json={"design": "amoled"})
        assert r.status_code == 200 and r.json()["design"] == "amoled"
        assert client.get("/api/profile", headers=H(1)).json()["design"]["design"] == "amoled"

        # one tap: the open app switches to minimal at once and stays there
        cu, su, _ = connect(client, 1)
        assert client.post(f"/api/admin/users/{u['id']}/design", headers=H(1), json={"locked": True}).status_code == 403
        r = client.post(f"/api/admin/users/{u['id']}/design", headers=H(ADMIN), json={"locked": True})
        assert r.status_code == 200 and r.json()["design"]["design"] == "minimal" and r.json()["design"]["design_locked"]
        pushed = recv(su, "design")
        assert pushed["design"] == "minimal" and pushed["design_locked"] is True
        r = client.post("/api/me/design", headers=H(1), json={"design": "glass"})
        assert r.status_code == 403 and r.json()["detail"] == "design_locked"
        detail = client.get(f"/api/admin/users/{u['id']}", headers=H(ADMIN)).json()["user"]
        assert detail["design"]["design_locked"] and detail["active_chats"] == 0
        client.post(f"/api/admin/users/{u['id']}/design", headers=H(ADMIN), json={"locked": False})
        assert recv(su, "design")["design_locked"] is False
        assert client.post("/api/me/design", headers=H(1), json={"design": "glass"}).json()["design"] == "glass"

        # everyone back to minimal
        r = client.post("/api/admin/designs/reset", headers=H(ADMIN), json={})
        assert r.status_code == 200 and r.json()["changed"] >= 1
        assert recv(su, "design_reset") == {"type": "design_reset"}
        assert client.get("/api/profile", headers=H(1)).json()["design"]["design"] == "minimal"
        actions = [x["action"] for x in client.get("/api/admin/logs", headers=H(ADMIN)).json()["items"]]
        assert {"design_lock", "design_unlock", "design_reset_all"} <= set(actions)
        time.sleep(0.3)
        close(cu)


# ------------------------------------------------------------ admin chat control

def test_admin_reads_watches_writes_and_ends_a_chat(tmp_path):
    app, hub = make_web(tmp_path, admin_ids=str(ADMIN))
    with TestClient(app) as client:
        ca, a, cb, b, match_id = pair(client)
        admin_user = register(client, ADMIN)
        cz, z, _ = connect(client, ADMIN)
        me = client.post("/api/bootstrap", headers=H(1), json={}).json()["user"]

        a.send_json({"type": "message", "kind": "text", "text": "salom", "client_id": "c1"})
        recv(b, "message"), recv(a, "ack")
        time.sleep(0.3)

        # the chats of a person, with the partner's Telegram ID
        assert client.get(f"/api/admin/users/{me['id']}/chats", headers=H(1)).status_code == 403
        chats = client.get(f"/api/admin/users/{me['id']}/chats", headers=H(ADMIN)).json()["items"]
        assert [c["match_id"] for c in chats] == [match_id]
        assert chats[0]["partner"]["telegram_id"] == 2 and chats[0]["partner_presence"] != "offline"

        log = client.get(f"/api/admin/chats/{match_id}", headers=H(ADMIN)).json()
        assert log["status"] == "active" and [m["text"] for m in log["items"]] == ["salom"]
        assert log["items"][0]["sender_id"] == me["id"]
        assert {p["telegram_id"] for p in log["members"]} == {1, 2}
        assert client.get("/api/admin/chats/999999", headers=H(ADMIN)).status_code == 404

        # live view: new messages and typing come to the admin's app
        assert client.post(f"/api/admin/chats/{match_id}/watch", headers=H(ADMIN), json={"on": True}).json()["on"]
        b.send_json({"type": "message", "kind": "text", "text": "qalesan", "client_id": "c2"})
        seen = recv(z, "admin_watch")
        assert seen["match_id"] == match_id and seen["message"]["text"] == "qalesan" and seen["message"]["sender_id"] != me["id"]

        # a note: both see it, marked as coming from the administration
        assert client.post(f"/api/admin/chats/{match_id}/note", headers=H(ADMIN), json={"text": "  "}).status_code == 400
        assert client.post(f"/api/admin/chats/{match_id}/note", headers=H(ADMIN), json={"text": "Qoidalarga amal qiling"}).status_code == 200
        na, nb = recv(a, "admin_note"), recv(b, "admin_note")
        assert na["text"] == nb["text"] == "Qoidalarga amal qiling" and na["match_id"] == match_id
        assert recv(z, "admin_watch")["message"]["kind"] == "admin"

        # end: both see "ended by the administration"; nothing more can be sent there
        assert client.post(f"/api/admin/chats/{match_id}/end", headers=H(ADMIN), json={}).status_code == 200
        assert recv(a, "ended")["by"] == "admin" and recv(b, "ended")["by"] == "admin"
        assert recv(z, "admin_watch_end")["type"] == "admin_watch_end"
        assert client.post(f"/api/admin/chats/{match_id}/note", headers=H(ADMIN), json={"text": "x"}).json()["detail"] == "chat_ended"
        assert match_id not in hub._watchers

        actions = [x["action"] for x in client.get("/api/admin/logs", headers=H(ADMIN)).json()["items"]]
        for action in ("view_chats", "view_chat", "chat_watch", "chat_note", "chat_end"):
            assert action in actions, action
        assert admin_user["registered"]
        time.sleep(0.3)
        close(ca, cb, cz)


def test_moderators_can_lock_designs_but_not_read_chats():
    from app.services import admin_service

    mod, adm = admin_service.PERMISSIONS[admin_service.ROLE_MODERATOR], admin_service.PERMISSIONS[admin_service.ROLE_ADMIN]
    assert "design" in mod and "chats" not in mod
    assert "chats" in adm


# ------------------------------------------------------------ texts, gifts, prices

def test_new_texts_gifts_and_prices():
    for lang, d in LOCALES.items():
        for key in luxe_service.GIFTS:
            assert d[f"app_gift_{key}"], (lang, key)
        for name in ("minimal", "glass", "amoled"):
            assert d[f"app_design_{name}"], (lang, name)
        assert "(v10)" in d["privacy"], lang  # the moderation access is disclosed
        # the bot announces the release with this text (engagement.announce_release)
        from app.core import release

        assert d[f"notify_whats_new_{release.APP_VERSION}"], lang
        assert release.CHANGELOG[0]["version"] == release.VERSION_LABEL and release.CHANGELOG[0]["items"][lang]
    # the app draws every gift the server sells
    src = (ROOT / "app/webapp/static/luxe.js").read_text(encoding="utf-8")
    drawn = re.search(r"const GIFTS = \{([^}]+)\}", src).group(1)
    assert set(re.findall(r"(\w+): '", drawn)) == set(luxe_service.GIFTS)
    # every text the new client code asks for exists in all three languages
    for name in ("v10.js", "admin.js", "settings.js", "games.js", "app.js", "me.js"):
        js = (ROOT / "app/webapp/static" / name).read_text(encoding="utf-8")
        used = {k for k in re.findall(r"S\('(app_[a-z0-9_]+)'", js) if not k.endswith("_")}
        for lang, d in LOCALES.items():
            assert not [k for k in used if k not in d], (name, lang)
    # Premium is not cheap: points price and the welcome gift
    from app.core.config import Settings

    s = Settings(bot_token="123456:TEST-TOKEN")
    assert s.points_premium_cost >= 400 and s.welcome_premium_days <= 3
    assert luxe_service.GIFTS["rose"][0] >= 15 and luxe_service.GIFTS["castle"] == (450, True)


@pytest.mark.parametrize("path", ["v10.js", "v10.css"])
def test_v10_assets_are_loaded(path):
    html = (ROOT / "app/webapp/static/index.html").read_text(encoding="utf-8")
    assert f"/static/{path}?v=" in html and 'data-design="minimal"' in html
