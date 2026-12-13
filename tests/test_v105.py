"""v10.5: group chats (Premium creates, 2-4 friends), "delete for me" / clear chat,
unsend of several messages and ending several chats at once."""

from __future__ import annotations

import time

from fastapi.testclient import TestClient

from tests.test_webapp import H, close, connect, make_web, pair, register

ADMIN = 900


def recv(sock, kind, limit=20):
    for _ in range(limit):
        msg = sock.receive_json()
        if msg.get("type") == kind:
            return msg
    raise AssertionError(kind)


def befriend(client, a_tg, a_id, b_tg, b_id):
    assert client.post(f"/api/friends/{b_id}/add", headers=H(a_tg), json={}).status_code == 200
    assert client.post(f"/api/friends/{a_id}/add", headers=H(b_tg), json={}).status_code == 200


def test_group_chat_lifecycle(tmp_path):
    app, hub = make_web(tmp_path, admin_ids=str(ADMIN))
    with TestClient(app) as client:
        users = {tg: register(client, tg) for tg in (1, 2, 3, 4, 5)}
        register(client, ADMIN)
        uid = {tg: u["id"] for tg, u in users.items()}

        # Premium only
        r = client.post("/api/groups", headers=H(1), json={"title": "Do'stlar", "members": [uid[2]]})
        assert r.status_code == 402 and r.json()["detail"] == "premium_required"
        assert client.get("/api/groups", headers=H(1)).json()["can_create"] is False
        client.post(f"/api/admin/users/{uid[1]}/premium", headers=H(ADMIN), json={"days": 30})
        r = client.post("/api/groups", headers=H(1), json={"title": "Do'stlar", "members": [uid[2]]})
        assert r.status_code == 400 and r.json()["detail"] == "not_friends"  # friends only
        for tg in (2, 3, 4, 5):
            befriend(client, 1, uid[1], tg, uid[tg])
        assert client.post("/api/groups", headers=H(1), json={"title": "  ", "members": [uid[2]]}).status_code == 400
        r = client.post("/api/groups", headers=H(1), json={"title": "Do'stlar", "members": [uid[2], uid[3], uid[4], uid[5]]})
        assert r.status_code == 409 and r.json()["detail"] == "group_full"  # 5 people > 4

        ca, a, _ = connect(client, 1)
        cb, b, _ = connect(client, 2)
        cc, c, _ = connect(client, 3)
        cd, d, _ = connect(client, 4)
        r = client.post("/api/groups", headers=H(1), json={"title": "Do'stlar", "emoji": "🎮", "members": [uid[2], uid[3]]})
        assert r.status_code == 200, r.text
        group = r.json()["group"]
        gid = group["id"]
        assert group["size"] == 3 and group["is_owner"] and group["emoji"] == "🎮"
        assert recv(b, "group_update")["group_id"] == gid and recv(c, "group_update")["group_id"] == gid
        listed = client.get("/api/groups", headers=H(2)).json()
        assert [g["id"] for g in listed["items"]] == [gid] and listed["can_create"] is False
        detail = client.get(f"/api/groups/{gid}", headers=H(2)).json()
        assert {p["id"] for p in detail["people"]} == {uid[1], uid[2], uid[3]}
        assert all("telegram_id" not in p and "username" not in p for p in detail["people"])  # chat profiles only

        # messages reach every member who has the app open
        a.send_json({"type": "group_message", "group_id": gid, "kind": "text", "text": "Salom hammaga", "client_id": "g1"})
        ack = recv(a, "group_ack")
        mb, mc = recv(b, "group_message"), recv(c, "group_message")
        assert mb["id"] == mc["id"] == ack["id"] and mb["text"] == "Salom hammaga" and mb["sender_id"] == uid[1]
        b.send_json({"type": "group_message", "group_id": gid, "kind": "text", "text": "Va alaykum", "reply_id": ack["id"],
                     "client_id": "g2"})
        reply = recv(a, "group_message")
        assert reply["reply"]["id"] == ack["id"] and reply["reply"]["sender_id"] == uid[1]
        recv(c, "group_message"), recv(b, "group_ack")
        c.send_json({"type": "group_typing", "group_id": gid})
        assert recv(a, "group_typing")["user_id"] == uid[3]
        # not a member: refused
        d.send_json({"type": "group_message", "group_id": gid, "kind": "text", "text": "men ham", "client_id": "x"})
        assert recv(d, "group_error")["code"] == "not_found"
        assert client.get(f"/api/groups/{gid}/messages", headers=H(4)).status_code == 404

        hist = client.get(f"/api/groups/{gid}/messages", headers=H(3)).json()["items"]
        assert hist[0]["dir"] == "system" and hist[0]["event"]["e"] == "created"
        assert [m["text"] for m in hist[1:]] == ["Salom hammaga", "Va alaykum"]
        assert client.get("/api/groups", headers=H(3)).json()["items"][0]["unread"] == 2
        client.post(f"/api/groups/{gid}/read", headers=H(3), json={"id": hist[-1]["id"]})
        assert client.get("/api/groups", headers=H(3)).json()["items"][0]["unread"] == 0

        # members: the owner adds and removes; the group never grows past 4
        assert client.post(f"/api/groups/{gid}/members", headers=H(2), json={"ids": [uid[4]]}).status_code == 403
        assert client.post(f"/api/groups/{gid}/members", headers=H(1), json={"ids": [uid[4], uid[5]]}).status_code == 409
        assert client.post(f"/api/groups/{gid}/members", headers=H(1), json={"ids": [uid[4]]}).json()["added"] == [uid[4]]
        assert recv(d, "group_update")["group_id"] == gid
        assert recv(b, "group_message")["event"]["e"] == "added"
        assert client.post(f"/api/groups/{gid}/rename", headers=H(3), json={"title": "X"}).status_code == 403
        r = client.post(f"/api/groups/{gid}/rename", headers=H(1), json={"title": "KIUT 💜", "emoji": "💜"})
        assert r.json() == {"title": "KIUT 💜", "emoji": "💜"}

        # delete for everyone: own messages; the owner may delete any
        assert client.post(f"/api/groups/{gid}/messages/delete", headers=H(3), json={"ids": [ack["id"]]}).json()["deleted"] == []
        assert client.post(f"/api/groups/{gid}/messages/delete", headers=H(1), json={"ids": [reply["id"]]}).json()["deleted"] == [reply["id"]]
        assert recv(c, "group_unsend")["ids"] == [reply["id"]]

        # leaving; the owner leaving hands the group over
        assert client.post(f"/api/groups/{gid}/leave", headers=H(2), json={}).json()["deleted"] is False
        assert recv(b, "group_removed")["by"] == "you"
        assert client.post(f"/api/groups/{gid}/members/{uid[4]}/remove", headers=H(1), json={}).status_code == 200
        assert recv(d, "group_removed")["by"] == "owner"
        r = client.post(f"/api/groups/{gid}/leave", headers=H(1), json={}).json()
        assert r["owner_id"] == uid[3] and not r["deleted"]
        assert client.get("/api/groups", headers=H(3)).json()["items"][0]["is_owner"] is True

        # the admin sees groups with Telegram IDs, can read and close them
        info = client.get(f"/api/admin/users/{uid[3]}/chats", headers=H(ADMIN)).json()
        assert info["groups"][0]["id"] == gid and info["groups"][0]["members"][0]["telegram_id"] == 3
        log = client.get(f"/api/admin/groups/{gid}", headers=H(ADMIN)).json()
        assert any(m.get("text") == "Salom hammaga" for m in log["items"])
        assert client.get(f"/api/admin/groups/{gid}", headers=H(3)).status_code == 403
        assert client.post(f"/api/admin/groups/{gid}/close", headers=H(ADMIN), json={}).status_code == 200
        assert recv(c, "group_removed")["by"] == "admin"
        assert client.get("/api/groups", headers=H(3)).json()["items"] == []
        time.sleep(0.3)
        close(ca, cb, cc, cd)


def test_delete_for_me_and_clear(tmp_path):
    app, hub = make_web(tmp_path)
    with TestClient(app) as client:
        ca, a, cb, b, match_id = pair(client)
        ids = []
        for i, text in enumerate(("bir", "ikki", "uch")):
            a.send_json({"type": "message", "kind": "text", "text": text, "client_id": f"c{i}"})
            recv(b, "message")
            ids.append(recv(a, "ack")["id"])
        time.sleep(0.3)
        r = client.post(f"/api/chats/{match_id}/messages/hide", headers=H(1), json={"ids": [ids[0]]})
        assert r.json() == {"hidden": 1}
        mine = client.get(f"/api/chats/{match_id}/messages", headers=H(1)).json()["items"]
        theirs = client.get(f"/api/chats/{match_id}/messages", headers=H(2)).json()["items"]
        assert [m["text"] for m in mine] == ["ikki", "uch"] and [m["text"] for m in theirs] == ["bir", "ikki", "uch"]
        # removed from both views: the row is gone
        client.post(f"/api/chats/{match_id}/messages/hide", headers=H(2), json={"ids": [ids[0]]})
        assert [m["text"] for m in client.get(f"/api/chats/{match_id}/messages", headers=H(2)).json()["items"]] == ["ikki", "uch"]
        # clear the whole chat for me
        assert client.post(f"/api/chats/{match_id}/messages/hide", headers=H(2), json={"all": True}).json()["hidden"] == 2
        assert client.get(f"/api/chats/{match_id}/messages", headers=H(2)).json()["items"] == []
        assert len(client.get(f"/api/chats/{match_id}/messages", headers=H(1)).json()["items"]) == 2
        register(client, 3)
        assert client.post(f"/api/chats/{match_id}/messages/hide", headers=H(3), json={"all": True}).status_code == 404

        # unsend several at once
        a.send_json({"type": "unsend", "ids": ids[1:]})
        got = {recv(b, "unsend")["id"], recv(b, "unsend")["id"]}
        assert got == set(ids[1:])

        # end chats picked in the list
        a.send_json({"type": "stop_many", "match_ids": [match_id, 999999]})
        assert recv(a, "ended")["by"] == "you" and recv(b, "ended")["match_id"] == match_id
        time.sleep(0.3)
        close(ca, cb)


def test_v105_texts_and_assets():
    import json
    import pathlib
    import re

    from app.core import release

    root = pathlib.Path(__file__).resolve().parents[1]
    locales = {lang: json.loads((root / "app/localization/locales" / f"{lang}.json").read_text(encoding="utf-8"))
               for lang in ("uz", "ru", "en")}
    assert any(r["version"] == "10.5" for r in release.CHANGELOG)  # v17 came after
    for lang, d in locales.items():
        assert d[f"notify_whats_new_{release.APP_VERSION}"] and d["notify_group_message"], lang
        assert "(v10.5)" in d["privacy"], lang  # groups and "delete for me" are disclosed
        assert release.CHANGELOG[0]["items"][lang], lang
        for ev in ("created", "added", "left", "removed", "renamed"):
            assert d[f"app_group_sys_{ev}"], (lang, ev)
    # every text the new client code asks for exists in all three languages
    for name in ("v105.js", "groups.js", "app.js", "social.js", "admin.js"):
        js = (root / "app/webapp/static" / name).read_text(encoding="utf-8")
        used = {k for k in re.findall(r"S\('(app_[a-z0-9_]+)'", js) if not k.endswith("_")}
        used |= {k for k in re.findall(r"K\.t\('(app_[a-z0-9_]+)'", js) if not k.endswith("_")}
        for lang, d in locales.items():
            assert not [k for k in used if k not in d], (name, lang, [k for k in used if k not in d])
    html = (root / "app/webapp/static/index.html").read_text(encoding="utf-8")
    for path in ("v105.js", "groups.js", "v105.css"):
        assert f"/static/{path}?v=" in html, path
