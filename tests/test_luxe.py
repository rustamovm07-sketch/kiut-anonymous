"""v5 luxury layer: styled profiles, gifts, views, boosts, leaderboard, notes, spins and new chat extras."""

from __future__ import annotations

import asyncio

from app.database.repositories import user_repo
from tests.test_social import make_premium, matched_pair, recv_until, user_id_of
from tests.test_webapp import H, register, web  # noqa: F401  (fixture re-export)


def give_points(hub, telegram_id: int, points: int) -> None:
    async def run():
        async with hub._sf() as session:
            user = await user_repo.get_by_telegram_id(session, telegram_id)
            user.points = points
            await session.commit()

    asyncio.run(run())


def test_styled_profile_and_premium_looks(web):
    client, hub = web
    register(client, 1)
    opts = client.get("/api/me/profile", headers=H(1)).json()["options"]
    assert "happy" in opts["moods"] and "gold" in opts["premium_covers"] and opts["frames"][0] == "none"

    p = client.put("/api/me/profile", headers=H(1), json={
        "nickname": "Malika", "mood": "chill", "status": "  Kofe va kitob  ", "looking_for": ["friends", "study"],
        "cover": "ocean",
    }).json()["profile"]
    assert p["mood"] == "chill" and p["status"] == "Kofe va kitob" and p["looking_for"] == ["friends", "study"]
    assert p["cover"] == "ocean" and p["frame"] == "none" and not p["name_glow"]

    bad = [{"mood": "angry"}, {"looking_for": ["friends", "talk", "study", "games"]}, {"status": "t.me/x"},
           {"status": "x" * 41}]
    assert [client.put("/api/me/profile", headers=H(1), json=b).status_code for b in bad] == [400, 400, 400, 400]
    for patch in ({"cover": "gold"}, {"frame": "neon"}, {"name_glow": True}):
        assert client.put("/api/me/profile", headers=H(1), json=patch).status_code == 402

    make_premium(hub, 1)
    p = client.put("/api/me/profile", headers=H(1), json={"cover": "gold", "frame": "neon", "name_glow": True}).json()["profile"]
    assert (p["cover"], p["frame"], p["name_glow"]) == ("gold", "neon", True)

    # Another person sees the look on the open card, and the visit is counted once a day.
    register(client, 2)
    me1 = user_id_of(hub, 1)
    card = client.get(f"/api/people/{me1}", headers=H(2)).json()["person"]
    assert card["frame"] == "neon" and card["mood"] == "chill" and card["looking_for"] == ["friends", "study"]
    assert card["showcase"]["level"]["level"] == 1 and "premium" in card["showcase"]["badges"]
    assert card["note"] is None  # private notes are Premium
    client.get(f"/api/people/{me1}", headers=H(2))
    assert client.get("/api/me/profile", headers=H(1)).json()["profile"]["views"] == 1
    views = client.get("/api/me/views", headers=H(1)).json()
    assert views["total"] == 1 and not views["locked"] and views["items"][0]["id"] == user_id_of(hub, 2)
    free_views = client.get("/api/me/views", headers=H(2)).json()
    assert free_views["locked"] and free_views["items"] == []


def test_gifts_points_and_notifications(web):
    client, hub = web
    from tests.test_webapp import connect

    register(client, 1)
    register(client, 2)
    to = user_id_of(hub, 2)
    cb, b, _ = connect(client, 2)
    try:  # v20.1: a failed assert must not leave the socket open (the whole suite hung on it)
        _gifts_flow(client, hub, to, b)
    finally:
        cb.__exit__(None, None, None)


def _gifts_flow(client, hub, to, b):
    assert client.post(f"/api/people/{to}/gift", headers=H(1), json={"gift": "rose"}).json()["detail"] == "not_enough_points"
    from app.services.luxe_service import GIFTS

    give_points(hub, 1, 50)
    r = client.post(f"/api/people/{to}/gift", headers=H(1), json={"gift": "rose"}).json()
    assert r["ok"] and r["points"] == 50 - GIFTS["rose"][0]
    push = recv_until(b, "gift")
    assert push["gift"] == "rose" and push["from"]["id"] == user_id_of(hub, 1) and not push["anonymous"]
    # Premium gifts and anonymous gifts need Premium; unknown gifts and self-gifts are refused.
    assert client.post(f"/api/people/{to}/gift", headers=H(1), json={"gift": "crown"}).status_code == 402
    assert client.post(f"/api/people/{to}/gift", headers=H(1), json={"gift": "rose", "anonymous": True}).status_code == 402
    assert client.post(f"/api/people/{to}/gift", headers=H(1), json={"gift": "car"}).status_code == 400
    assert client.post(f"/api/people/{user_id_of(hub, 1)}/gift", headers=H(1), json={"gift": "rose"}).status_code == 409

    make_premium(hub, 1)
    give_points(hub, 1, 500)
    # v17: Premium gets a gift discount on points prices
    from app.core import plans
    from app.core.config import get_settings

    discount = plans.perks(get_settings(), "premium").gift_discount
    crown = max(1, round(GIFTS["crown"][0] * (100 - discount) / 100))
    assert client.post(f"/api/people/{to}/gift", headers=H(1), json={"gift": "crown", "anonymous": True}).json()["points"] == 500 - crown
    push = recv_until(b, "gift")
    assert push["anonymous"] and push["from"] is None
    inbox = client.get("/api/me/gifts", headers=H(2)).json()
    assert inbox["total"] == 2 and inbox["counts"] == {"rose": 1, "crown": 1}
    assert inbox["items"][0]["from"] is None and inbox["items"][1]["from"]["id"] == user_id_of(hub, 1)


def test_boost_spin_notes_and_leaderboard(web):
    client, hub = web
    register(client, 1)
    register(client, 2)
    assert client.post("/api/me/boost", headers=H(1), json={}).json()["detail"] == "nickname_required"
    client.put("/api/me/profile", headers=H(1), json={"nickname": "Bobur"})
    assert client.post("/api/me/boost", headers=H(1), json={}).json()["detail"] == "not_enough_points"
    give_points(hub, 1, 100)
    r = client.post("/api/me/boost", headers=H(1), json={}).json()
    assert r["points"] == 40 and r["boost_until"]
    assert client.get("/api/me/profile", headers=H(1)).json()["profile"]["boosted"] is True

    # Lucky spin: one a day on the free plan, the prize comes from the server.
    status = client.get("/api/me/spin", headers=H(2)).json()
    assert status["left"] == 1 and status["allowed"] == 1
    s = client.post("/api/me/spin", headers=H(2), json={}).json()
    assert s["prize"] in status["prizes"] and s["points"] == s["prize"] and s["left"] == 0
    assert client.post("/api/me/spin", headers=H(2), json={}).json()["detail"] == "spin_used"
    make_premium(hub, 2)
    assert client.post("/api/me/spin", headers=H(2), json={}).status_code == 200  # Premium: a second spin

    # Private notes are Premium and visible only to their owner.
    one = user_id_of(hub, 1)
    assert client.put(f"/api/people/{user_id_of(hub, 2)}/note", headers=H(1), json={"text": "x"}).status_code == 402
    assert client.put(f"/api/people/{one}/note", headers=H(2), json={"text": "Futbolni yaxshi koʻradi"}).json()["note"]
    assert client.get(f"/api/people/{one}", headers=H(2)).json()["person"]["note"] == "Futbolni yaxshi koʻradi"
    assert client.put(f"/api/people/{one}/note", headers=H(2), json={"text": ""}).json()["note"] == ""

    board = client.get("/api/leaderboard?kind=chats", headers=H(2)).json()
    assert board["kind"] == "chats" and board["items"] == []  # nobody has chatted yet
    assert client.get("/api/leaderboard?kind=money", headers=H(2)).status_code == 400


def test_chat_spoiler_pin_burst_and_new_games(web):
    client, hub = web
    ca, a, cb, b, ma, mb = matched_pair(client)
    a.send_json({"type": "message", "kind": "text", "text": "sir", "spoiler": True, "client_id": "s1"})
    msg = recv_until(b, "message")
    assert msg["spoiler"] is True and msg["text"] == "sir"
    recv_until(a, "ack")

    b.send_json({"type": "pin", "match_id": ma["match_id"], "id": msg["id"], "text": "sir"})
    assert recv_until(a, "pin") == {"type": "pin", "match_id": ma["match_id"], "id": msg["id"], "text": "sir", "by": "partner"}
    assert recv_until(b, "pin")["by"] == "you"
    b.send_json({"type": "pin", "id": None})
    assert recv_until(a, "pin")["id"] is None

    a.send_json({"type": "burst", "emoji": "🎉"})
    assert recv_until(a, "error")["code"] == "premium_required"
    make_premium(hub, 1)
    a.send_json({"type": "burst", "emoji": "🎉"})
    assert recv_until(b, "burst") == {"type": "burst", "match_id": ma["match_id"], "emoji": "🎉", "by": "partner"}

    a.send_json({"type": "game", "game": "tod", "mode": "dare"})
    tod = recv_until(b, "game")
    assert tod["game"] == "tod" and tod["mode"] == "dare" and 1 <= tod["value"] <= 20

    a.send_json({"type": "game", "game": "wyr"})
    wyr = recv_until(b, "game")
    assert wyr["game"] == "wyr" and 1 <= wyr["value"] <= 20
    b.send_json({"type": "wyr_vote", "id": wyr["id"], "pick": "b"})
    assert recv_until(a, "wyr_vote") == {"type": "wyr_vote", "match_id": ma["match_id"], "id": wyr["id"], "pick": "b", "by": "partner"}
    b.send_json({"type": "wyr_vote", "id": tod["id"], "pick": "a"})  # not a WYR card: ignored
    b.send_json({"type": "typing"})
    assert recv_until(a, "typing")["type"] == "typing"
    ca.__exit__(None, None, None)
    cb.__exit__(None, None, None)
