"""v4: open profiles, smart search, chat extras, friends, invites, ratings and free-plan limits."""

from __future__ import annotations

import asyncio
import base64
from datetime import timedelta

from app.database.base import utcnow
from app.database.repositories import user_repo
from tests.test_webapp import H, connect, register, web  # noqa: F401  (fixture re-export)


def recv_until(sock, kind: str, limit: int = 10) -> dict:
    """Skip side events (partner cards etc.) until a message of `kind` arrives."""
    for _ in range(limit):
        msg = sock.receive_json()
        if msg.get("type") == kind:
            return msg
    raise AssertionError(f"{kind} not received")


def make_premium(hub, uid_telegram: int) -> None:
    async def run():
        async with hub._sf() as session:
            user = await user_repo.get_by_telegram_id(session, uid_telegram)
            user.is_premium = True
            user.premium_until = utcnow() + timedelta(days=30)
            await session.commit()
            return user.id

    user_id = asyncio.run(run())
    hub._prefs.pop(user_id, None)


def user_id_of(hub, telegram_id: int) -> int:
    async def run():
        async with hub._sf() as session:
            return (await user_repo.get_by_telegram_id(session, telegram_id)).id

    return asyncio.run(run())


def matched_pair(client):
    register(client, 1)
    register(client, 2, "en")
    ca, a, _ = connect(client, 1)
    cb, b, _ = connect(client, 2)
    a.send_json({"type": "search"})
    assert recv_until(a, "searching")["waiting"] == 0
    b.send_json({"type": "search"})
    mb = recv_until(b, "matched")
    ma = recv_until(a, "matched")
    return ca, a, cb, b, ma, mb


def test_profile_edit_and_open_card(web):
    client, hub = web
    register(client, 1)
    r = client.get("/api/me/profile", headers=H(1)).json()
    assert r["profile"]["completeness"] == 0 and len(r["options"]["avatars"]) == 20
    assert r["limits"]["searches_limit"] == 40

    body = {"nickname": "Sardor", "avatar": "fox", "color": "blue", "gender": "m", "course": 2,
            "faculty": "it", "bio": "Salom", "interests": ["music", "it", "games"]}
    p = client.put("/api/me/profile", headers=H(1), json=body).json()["profile"]
    assert p["nickname"] == "Sardor" and p["completeness"] == 100
    # Premium-only things are refused on the free plan; links are refused always.
    assert client.put("/api/me/profile", headers=H(1), json={"avatar": "crown"}).status_code == 402
    assert client.put("/api/me/profile", headers=H(1), json={"incognito": True}).status_code == 402
    assert client.put("/api/me/profile", headers=H(1), json={"bio": "t.me/x"}).json()["detail"] == "links_blocked"
    assert client.put("/api/me/profile", headers=H(1), json={"interests": ["music"] * 2 + list("abcdefghij")}).status_code == 200
    assert client.post("/api/bootstrap", headers=H(1), json={}).json()["profile"]["nickname"] == "Sardor"

    register(client, 2)
    me = user_id_of(hub, 1)
    card = client.get(f"/api/people/{me}", headers=H(2)).json()["person"]
    assert card["nickname"] == "Sardor" and card["presence"] == "offline" and not card["friend"]

    make_premium(hub, 1)
    r = client.put("/api/me/profile", headers=H(1), json={"incognito": True})
    assert r.status_code == 200 and r.json()["profile"]["incognito"], r.text
    hidden = client.get(f"/api/people/{me}", headers=H(2)).json()["person"]
    assert hidden["incognito"] and "nickname" not in hidden


def test_partner_card_and_background_search(web):
    client, hub = web
    register(client, 1)
    register(client, 2, "en")
    client.put("/api/me/profile", headers=H(2), json={"nickname": "Lola", "interests": ["music"]})
    client.put("/api/me/profile", headers=H(1), json={"interests": ["music", "it"]})

    # User 2 searches and closes the app: they stay in the queue (background search).
    cb, b, _ = connect(client, 2)
    b.send_json({"type": "search"})
    recv_until(b, "searching")
    cb.__exit__(None, None, None)
    import time

    time.sleep(0.5)
    ca, a, _ = connect(client, 1)
    a.send_json({"type": "search"})
    m = recv_until(a, "matched")
    assert m["partner"]["nickname"] == "Lola" and m["partner"]["common"] == ["music"]
    assert not m["partner_online"]
    # When user 2 opens the app again, the chat is waiting for them.
    cb, b, ready = connect(client, 2)
    assert [c["match_id"] for c in ready["chats"]] == [m["match_id"]]
    assert ready["chats"][0]["partner"]["id"] == user_id_of(hub, 1)
    ca.__exit__(None, None, None)
    cb.__exit__(None, None, None)


def test_reply_react_unsend_edit(web):
    client, hub = web
    ca, a, cb, b, ma, _ = matched_pair(client)
    a.send_json({"type": "message", "kind": "text", "text": "salom", "client_id": "c1"})
    msg = recv_until(b, "message")
    recv_until(a, "ack")

    b.send_json({"type": "message", "kind": "text", "text": "va alaykum", "client_id": "c2",
                 "reply": {"id": msg["id"], "text": "salom"}})
    reply = recv_until(a, "message")
    assert reply["reply"] == {"id": msg["id"], "text": "salom", "mine": True}
    recv_until(b, "ack")

    b.send_json({"type": "react", "id": msg["id"], "emoji": "🔥"})
    assert recv_until(a, "react") == {"type": "react", "match_id": ma["match_id"], "id": msg["id"], "emoji": "🔥", "by": "partner"}
    assert recv_until(b, "react")["by"] == "you"

    # Only the sender can take a message back.
    b.send_json({"type": "unsend", "id": msg["id"]})
    assert recv_until(b, "error")["code"] == "cannot_unsend"
    a.send_json({"type": "unsend", "id": msg["id"]})
    assert recv_until(b, "unsend")["id"] == msg["id"]
    assert recv_until(a, "unsent")["id"] == msg["id"]

    # v6: everyone can edit a fresh message (15 minutes; Premium 48 hours).
    b.send_json({"type": "edit", "id": reply["id"], "text": "hey"})
    assert recv_until(a, "edit") == {"type": "edit", "match_id": ma["match_id"], "id": reply["id"], "text": "hey"}
    assert recv_until(b, "edited")["text"] == "hey"
    make_premium(hub, 2)

    # View-once photo is Premium as well.
    png = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"0" * 32).decode()
    a.send_json({"type": "message", "kind": "image", "image": png, "once": True, "client_id": "i1"})
    assert recv_until(a, "error")["code"] == "premium_required"
    b.send_json({"type": "message", "kind": "image", "image": png, "once": True, "client_id": "i2"})
    assert recv_until(a, "message")["once"] is True
    ca.__exit__(None, None, None)
    cb.__exit__(None, None, None)


def test_games_icebreaker_contact_friend_rating(web):
    client, hub = web
    ca, a, cb, b, ma, _ = matched_pair(client)
    a.send_json({"type": "game", "game": "dice"})
    ga, gb = recv_until(a, "game"), recv_until(b, "game")
    assert ga["value"] == gb["value"] and 1 <= ga["value"] <= 6 and ga["by"] == "you" and gb["by"] == "partner"

    a.send_json({"type": "game", "game": "rps", "choice": "rock"})
    assert recv_until(a, "game")["state"] == "waiting"
    assert recv_until(b, "game")["state"] == "invited"
    b.send_json({"type": "game", "game": "rps", "choice": "paper"})
    ra, rb = recv_until(a, "game"), recv_until(b, "game")
    assert ra["outcome"] == "lose" and rb["outcome"] == "win" and ra["partner"] == "paper"

    a.send_json({"type": "icebreaker"})
    ice = recv_until(a, "icebreaker")
    assert 1 <= ice["n"] <= 30 and recv_until(b, "icebreaker")["n"] == ice["n"]

    # Contacts only after both agree.
    a.send_json({"type": "contact"})
    assert recv_until(a, "contact_requested")
    assert recv_until(b, "contact_request")
    b.send_json({"type": "contact"})
    assert "link" in recv_until(b, "contact")["contact"]
    assert recv_until(a, "contact")["contact"]["link"].startswith("tg://user?id=")

    a.send_json({"type": "friend"})
    assert recv_until(a, "friend_requested")
    assert recv_until(b, "friend_request")
    b.send_json({"type": "friend"})
    assert recv_until(b, "friends")["user"]["id"] == user_id_of(hub, 1)
    assert recv_until(a, "friends")
    friends = client.get("/api/friends", headers=H(1)).json()
    assert [f["id"] for f in friends["items"]] == [user_id_of(hub, 2)] and friends["items"][0]["presence"] == "chat"

    a.send_json({"type": "stop"})
    recv_until(a, "ended")
    match_id = ma["match_id"]
    assert client.post("/api/chat/rate", headers=H(1), json={"match_id": match_id, "value": 1}).status_code == 200
    assert client.post("/api/chat/rate", headers=H(1), json={"match_id": match_id, "value": 1}).json()["detail"] == "already_rated"
    assert client.post("/api/chat/rate", headers=H(3), json={"match_id": match_id, "value": 1}).status_code in (401, 403, 404)
    ca.__exit__(None, None, None)
    cb.__exit__(None, None, None)


def test_online_people_and_invites(web):
    client, hub = web
    for uid in (1, 2, 3):
        register(client, uid)
    client.put("/api/me/profile", headers=H(2), json={"nickname": "Bek"})
    client.put("/api/me/profile", headers=H(3), json={"nickname": "Hidden", "visible_online": False})
    ca, a, _ = connect(client, 1)
    cb, b, _ = connect(client, 2)
    cc, c, _ = connect(client, 3)
    people = client.get("/api/people/online", headers=H(1)).json()["items"]
    assert [p["nickname"] for p in people] == ["Bek"]

    bid = user_id_of(hub, 2)
    a.send_json({"type": "invite", "user_id": bid})
    sent = recv_until(a, "invite_sent")
    inv = recv_until(b, "invite")
    assert inv["invite_id"] == sent["invite_id"] and not inv["friend"]
    b.send_json({"type": "invite_answer", "invite_id": inv["invite_id"], "accept": False})
    assert recv_until(a, "invite_declined")

    # Free plan: 3 invites to strangers a day.
    for _ in range(2):
        a.send_json({"type": "invite", "user_id": bid})
        recv_until(a, "invite_sent")
    a.send_json({"type": "invite", "user_id": bid})
    assert recv_until(a, "limit")["kind"] == "invites"

    # Invites from Premium users are unlimited; accepting opens the chat for both.
    make_premium(hub, 3)
    c.send_json({"type": "invite", "user_id": bid})
    cid = user_id_of(hub, 3)
    inv = recv_until(b, "invite")
    while inv["from"]["id"] != cid:  # skip the earlier invites from user 1
        inv = recv_until(b, "invite")
    b.send_json({"type": "invite_answer", "invite_id": inv["invite_id"], "accept": True})
    mb = recv_until(b, "matched")
    assert mb["partner"]["nickname"] == "Hidden"
    assert recv_until(c, "matched")["partner"]["nickname"] == "Bek"
    # Inviting someone you already chat with just opens that chat again.
    c.send_json({"type": "invite", "user_id": bid})
    again = recv_until(c, "matched")
    assert again["match_id"] == mb["match_id"] and again["open"] is True
    for ctx in (ca, cb, cc):
        ctx.__exit__(None, None, None)


def test_two_people_can_meet_again_after_stop_but_not_right_after_next(web):
    client, hub = web
    ca, a, cb, b, ma, _ = matched_pair(client)
    a.send_json({"type": "stop"})
    recv_until(a, "ended")
    recv_until(b, "ended")
    # Only two people online: after "stop" they must not wait for each other forever.
    a.send_json({"type": "search"})
    recv_until(a, "searching")
    b.send_json({"type": "search"})
    m = recv_until(b, "matched")
    assert m["match_id"] != ma["match_id"]
    recv_until(a, "matched")
    # "Next" means "someone else, please": the skipped person is not offered right away.
    a.send_json({"type": "next"})
    recv_until(b, "ended")
    assert recv_until(a, "searching")
    b.send_json({"type": "search"})
    assert recv_until(b, "searching")["waiting"] == 1
    ca.__exit__(None, None, None)
    cb.__exit__(None, None, None)


def test_hourly_search_limit_and_premium_filters(web):
    client, hub = web
    hub._settings.free_hourly_searches = 2
    register(client, 1)
    ca, a, _ = connect(client, 1)
    for _ in range(2):
        a.send_json({"type": "search"})
        recv_until(a, "searching")
        a.send_json({"type": "cancel_search"})
        recv_until(a, "idle")
    a.send_json({"type": "search"})
    limit = recv_until(a, "limit")
    assert (limit["kind"], limit["limit"], limit["period"]) == ("searches", 2, "hour")
    assert limit["reset_at"]
    lim = client.get("/api/me/limits", headers=H(1)).json()
    assert lim["hour_searches_used"] == 2 and lim["hour_searches_limit"] == 2 and lim["searches_left"] == 0

    # Premium filters: a man looking for women is not matched with another man.
    register(client, 2)
    register(client, 3)
    make_premium(hub, 2)
    client.put("/api/me/profile", headers=H(2), json={"gender": "m"})
    client.put("/api/me/profile", headers=H(3), json={"gender": "m"})
    cb, b, _ = connect(client, 2)
    cc, c, _ = connect(client, 3)
    b.send_json({"type": "search", "filters": {"gender": "f"}})
    recv_until(b, "searching")
    c.send_json({"type": "search"})
    assert recv_until(c, "searching")["waiting"] == 1
    for ctx in (ca, cb, cc):
        ctx.__exit__(None, None, None)
