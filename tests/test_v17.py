"""v17: tiers (Plus ... VIP+), the Stars shop, stickers, points stakes on games, staff chats with
anyone, admin cleanup / cache tools and the release bump."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core import plans, release, stickers
from app.core.config import Settings
from app.database.models import Gift, User, UserItem
from app.services import luxe_service, shop_service
from tests.test_webapp import H, close, connect, make_web, pair, register

ADMIN = 900
LOCALES = Path(__file__).resolve().parents[1] / "app" / "localization" / "locales"


def recv(sock, kind, limit=30, **match):
    for _ in range(limit):
        msg = sock.receive_json()
        if msg.get("type") == kind and all(msg.get(k) == v for k, v in match.items()):
            return msg
    raise AssertionError(kind)


def test_tier_perks_grow_with_rank():
    s = Settings(bot_token="123456:TEST")
    rows = {r["tier"]: r for r in plans.overview(s)}
    assert list(rows) == list(plans.TIERS)
    assert plans.perks(s, "vip").active_chats >= plans.UNLIMITED and plans.perks(s, "vip").history_hours is None
    assert plans.perks(s, "vip").idle_forever and not plans.perks(s, "premium").idle_forever
    assert plans.perks(s, "vip_plus").stickers_all
    prices = [shop_service.tier_price(s, t, "1m") for t in plans.TIERS]
    assert prices == sorted(prices) and len(set(prices)) == len(prices)  # every step costs more
    assert shop_service.tier_price(s, "premium", "1m") == s.premium_stars_price
    # Stars-only gifts cannot be sent for points
    assert set(luxe_service.STAR_ONLY) <= set(luxe_service.GIFTS)
    assert all(luxe_service.stars_price(g) >= 1 for g in luxe_service.GIFTS)
    assert stickers.emoji_of("basic.1") == "😀" and stickers.parse("basic.99") is None and stickers.parse("x") is None


def test_shop_catalog_admin_tiers_and_invoice_checks(tmp_path):
    app, hub = make_web(tmp_path, admin_ids=str(ADMIN))
    with TestClient(app) as client:
        me = register(client, 1)
        register(client, ADMIN)
        shop = client.get("/api/shop", headers=H(1)).json()
        assert shop["tier"] == "free" and [t["tier"] for t in shop["tiers"]] == list(plans.TIERS)
        assert {p["code"]: p["owned"] for p in shop["stickers"]}["basic"] is True
        assert {p["code"]: p["owned"] for p in shop["stickers"]}["animals"] is False
        assert not any(g["stars_only"] for g in shop["gifts"]) and shop["points"]  # v20: gifts for points only
        # no bot in tests: the invoice is checked first, then refused for lack of a payment bot
        assert client.post("/api/shop/invoice", headers=H(1), json={"sku": "nope"}).json()["detail"] == "invalid"
        assert client.post("/api/shop/invoice", headers=H(1), json={"sku": "t.vip.1m"}).status_code == 503
        assert client.post("/api/shop/invoice", headers=H(1), json={"sku": "g.dragon", "to": me["id"]}).status_code == 400

        # staff give any tier; VIP lifts the chat limit
        r = client.post(f"/api/admin/users/{me['id']}/premium", headers=H(ADMIN), json={"days": 30, "tier": "vip"})
        assert r.status_code == 200 and r.json()["user"]["tier"] == "vip"
        boot = client.post("/api/bootstrap", headers=H(1), json={}).json()
        assert boot["user"]["tier"] == "vip" and boot["config"]["chats_mine"] >= plans.UNLIMITED
        assert boot["config"]["history_hours_mine"] is None
        # a lower tier while VIP runs would waste it
        r = client.post("/api/shop/invoice", headers=H(1), json={"sku": "t.plus.1m"})
        assert r.status_code == 409 and r.json()["detail"] == "tier_lower"
        assert client.get("/api/stickers", headers=H(1)).json()["packs"][-1]["owned"] is True  # the VIP pack


def test_shop_payment_gives_goods_once(tmp_path):
    app, hub = make_web(tmp_path, admin_ids=str(ADMIN))
    with TestClient(app) as client:
        buyer = register(client, 1)
        friend = register(client, 2)
    s = hub._settings

    async def run():
        async with hub._sf() as session:
            user = await session.get(User, buyer["id"])
            points0 = user.points
            payload = shop_service.make_payload(user, "pts.500")
            assert await shop_service.check_pre_checkout(session, s, 1, payload, "XTR", 25) == ""
            assert await shop_service.check_pre_checkout(session, s, 1, payload, "XTR", 1) == "price"
            assert await shop_service.check_pre_checkout(session, s, 2, payload, "XTR", 25) == "user"
            got = await shop_service.record(session, s, 1, "c1", payload, "XTR", 25)
            assert got.kind == "points" and got.user.points == points0 + 500
            dup = await shop_service.record(session, s, 1, "c1", payload, "XTR", 25)
            assert dup.duplicate

            got = await shop_service.record(session, s, 1, "c2", shop_service.make_payload(user, "t.premium_plus.1m"), "XTR",
                                            shop_service.tier_price(s, "premium_plus", "1m"))
            assert got.user.tier == "premium_plus" and got.user.has_premium()

            await shop_service.record(session, s, 1, "c3", shop_service.make_payload(user, "stk.animals"), "XTR", 25)
            assert "animals" in await shop_service.owned_packs(session, user.id)
            assert await shop_service.check_pre_checkout(
                session, s, 1, shop_service.make_payload(user, "stk.animals"), "XTR", 25) == "already_owned"

            got = await shop_service.record(session, s, 1, "c4", shop_service.make_payload(user, "g.dragon", f"{friend['id']}a"),
                                            "XTR", luxe_service.stars_price("dragon"))
            assert got.kind == "gift" and got.gift_to == friend["id"] and got.anonymous
            gift = await session.scalar(select(Gift).where(Gift.to_id == friend["id"]))
            assert gift.gift == "dragon" and gift.anonymous
            assert await session.scalar(select(UserItem).where(UserItem.user_id == user.id)) is not None

    asyncio.run(run())


def test_stickers_in_chat(tmp_path):
    app, hub = make_web(tmp_path)
    with TestClient(app) as client:
        ca, a, cb, b, match_id = pair(client)
        a.send_json({"type": "message", "kind": "sticker", "text": "kiut.3", "client_id": "s1"})
        got = recv(b, "message")
        assert got["kind"] == "sticker" and got["text"] == "kiut.3"
        a.send_json({"type": "message", "kind": "sticker", "text": "animals.1", "client_id": "s2"})  # not bought
        assert recv(a, "error", code="sticker_locked")["client_id"] == "s2"
        a.send_json({"type": "message", "kind": "sticker", "text": "basic.999", "client_id": "s3"})
        assert recv(a, "error", code="invalid")["client_id"] == "s3"
        close(ca, cb)


def test_points_stake_winner_takes_both(tmp_path):
    app, hub = make_web(tmp_path, admin_ids=str(ADMIN))
    with TestClient(app) as client:
        ca, a, cb, b, match_id = pair(client)
        register(client, ADMIN)
        ids = {}
        for tg in (1, 2):
            ids[tg] = client.post("/api/bootstrap", headers=H(tg), json={}).json()["user"]["id"]
            client.post(f"/api/admin/users/{ids[tg]}/points", headers=H(ADMIN), json={"delta": 200})
        start = {tg: client.post("/api/bootstrap", headers=H(tg), json={}).json()["user"]["points"] for tg in (1, 2)}

        a.send_json({"type": "game", "game": "ttt", "stake": 5})  # below the minimum
        assert recv(a, "error", code="stake_invalid")
        a.send_json({"type": "game", "game": "coin", "stake": 50})  # luck games cannot be staked
        recv(a, "error", code="stake_invalid")
        a.send_json({"type": "game", "game": "ttt", "stake": 50})
        ev = recv(b, "game")
        assert ev["stake"] == 50 and ev["by"] == "partner"
        assert recv(a, "points")["points"] == start[1] - 50
        a.send_json({"type": "board_move", "id": ev["id"], "value": 0})  # not accepted yet: ignored
        b.send_json({"type": "stake_answer", "id": ev["id"], "accept": True})
        view = recv(b, "board", id=ev["id"])
        assert view["accepted"] and view["starter"] == "partner" and view["turn"] == "partner"
        recv(a, "board", id=ev["id"])
        for who, cell in ((a, 0), (b, 3), (a, 1), (b, 4), (a, 2)):
            who.send_json({"type": "board_move", "id": ev["id"], "value": cell})
        for _ in range(10):
            end = recv(a, "board", id=ev["id"])
            if end.get("result"):
                break
        assert end["result"] == "win" and end["payout"] == 100
        close(ca, cb)
        after = {tg: client.post("/api/bootstrap", headers=H(tg), json={}).json()["user"]["points"] for tg in (1, 2)}
        assert after[1] == start[1] + 50 and after[2] == start[2] - 50


def test_staff_chat_with_anyone_and_maintenance(tmp_path):
    app, hub = make_web(tmp_path, admin_ids=str(ADMIN))
    with TestClient(app) as client:
        user = register(client, 1)
        register(client, ADMIN)
        cu, u, _ = connect(client, 1)
        cs, s, _ = connect(client, ADMIN)
        assert client.post(f"/api/admin/users/{user['id']}/chat", headers=H(1), json={}).status_code == 403
        r = client.post(f"/api/admin/users/{user['id']}/chat", headers=H(ADMIN), json={})
        assert r.status_code == 200
        match_id = r.json()["match_id"]
        mine = recv(u, "matched")
        assert mine["match_id"] == match_id and mine["partner"]["staff"] and mine["partner"]["id"] == 0
        assert mine.get("staff_chat") == "them"
        theirs = recv(s, "matched")
        assert theirs["staff_chat"] == "me" and theirs["partner"]["id"] == user["id"]
        # the same chat again, not a second one
        assert client.post(f"/api/admin/users/{user['id']}/chat", headers=H(ADMIN), json={}).json()["match_id"] == match_id
        s.send_json({"type": "message", "kind": "text", "text": "Salom, administratsiya", "match_id": match_id, "client_id": "x"})
        assert recv(u, "message")["text"] == "Salom, administratsiya"
        chats = client.get("/api/admin/chats", headers=H(ADMIN)).json()
        assert chats["total"] == 1 and chats["items"][0]["origin"] == "staff"
        assert client.get("/api/admin/chats", headers=H(1)).status_code == 403
        close(cu, cs)

        stats = client.get("/api/admin/maintenance", headers=H(ADMIN)).json()
        assert "chat" in stats and "cache" in stats and stats["kinds"]
        assert client.post("/api/admin/maintenance/cache", headers=H(ADMIN), json={}).status_code == 200
        r = client.post("/api/admin/maintenance/clean", headers=H(ADMIN), json={"kind": "orphans", "days": 0})
        assert r.status_code == 200 and r.json()["files"] == 0
        assert client.post("/api/admin/maintenance/clean", headers=H(ADMIN), json={"kind": "db", "days": 0}).status_code == 400


def test_release_v17_and_texts():
    assert any(r["version"] == "17.0" for r in release.CHANGELOG)
    for lang in ("uz", "ru", "en"):
        d = json.loads((LOCALES / f"{lang}.json").read_text(encoding="utf-8"))
        assert d["notify_whats_new_v17"] and "(v17)" in d["privacy"], lang
        for tier in plans.TIERS:
            assert d[f"app_tier_{tier}"], (lang, tier)
        for code in luxe_service.GIFTS:
            assert d[f"app_gift_{code}"], (lang, code)
        for pack in stickers.PACKS:
            assert d[f"app_stk_pack_{pack}"], (lang, pack)
        for key in ("shop_paid_tier", "shop_paid_points", "shop_invoice_tier", "notify_tier_gift", "notify_staff_chat"):
            assert d[key], (lang, key)
