"""v20: everything in the shop for points too (never points packs), gifts for points only,
"ball" renamed to "point", the release bump."""

from __future__ import annotations

import json
import re
from pathlib import Path

from fastapi.testclient import TestClient

from app.core import release
from app.services import luxe_service, shop_service
from tests.test_webapp import H, make_web, register

ADMIN = 900
LOCALES = Path(__file__).resolve().parents[1] / "app" / "localization" / "locales"


def test_points_buy_tiers_stickers_and_extras(tmp_path):
    app, hub = make_web(tmp_path, admin_ids=str(ADMIN))
    with TestClient(app) as client:
        me = register(client, 1)
        friend = register(client, 2)
        register(client, ADMIN)
        shop = client.get("/api/shop", headers=H(1)).json()
        premium_1m = next(t for t in shop["tiers"] if t["tier"] == "premium")["points"]["1m"]
        assert premium_1m == next(t for t in shop["tiers"] if t["tier"] == "premium")["prices"]["1m"] * shop["points_per_star"]

        # not enough points: nothing changes
        r = client.post("/api/shop/points", headers=H(1), json={"sku": "t.premium.1m"})
        assert r.status_code == 409 and r.json()["detail"] == "not_enough_points"
        client.post(f"/api/admin/users/{me['id']}/points", headers=H(ADMIN), json={"delta": premium_1m + 2000})
        start = client.post("/api/bootstrap", headers=H(1), json={}).json()["user"]["points"]

        r = client.post("/api/shop/points", headers=H(1), json={"sku": "t.premium.1m"})
        assert r.status_code == 200, r.text
        assert r.json()["tier"] == "premium" and r.json()["points"] == start - premium_1m

        animals = next(p for p in client.get("/api/shop", headers=H(1)).json()["stickers"] if p["code"] == "animals")
        r = client.post("/api/shop/points", headers=H(1), json={"sku": "stk.animals"})
        assert r.status_code == 200 and r.json()["points"] == start - premium_1m - animals["points"]
        assert client.post("/api/shop/points", headers=H(1), json={"sku": "stk.animals"}).json()["detail"] == "already_owned"
        r = client.post("/api/shop/points", headers=H(1), json={"sku": "boost.5"})
        assert r.status_code == 200
        assert client.get("/api/shop", headers=H(1)).json()["balance"]["boosts"] == 5

        # points packs are Stars-only; gifts are not sold in the shop at all
        assert client.post("/api/shop/points", headers=H(1), json={"sku": "pts.500"}).json()["detail"] == "invalid"
        assert client.post("/api/shop/points", headers=H(1), json={"sku": "g.rose"}).json()["detail"] == "invalid"
        assert client.post("/api/shop/invoice", headers=H(1), json={"sku": "g.rose", "to": friend["id"]}).status_code == 400

        # a rare gift for points (Premium gift: the buyer has Premium now)
        before = client.post("/api/bootstrap", headers=H(1), json={}).json()["user"]["points"]
        r = client.post(f"/api/people/{friend['id']}/gift", headers=H(1), json={"gift": "dragon", "anonymous": False})
        assert r.status_code == 200 and r.json()["points"] < before

        # the rewards page sells a Premium week at the shop price
        redeem = client.get("/api/me/rewards", headers=H(2)).json()["redeem"]
        assert redeem["days"] == 7 and redeem["cost"] >= 400


def test_gifts_have_points_prices():
    assert not luxe_service.STAR_ONLY
    assert all(price > 0 for price, _ in luxe_service.GIFTS.values())
    assert shop_service.POINTS_PER_STAR >= max(n / s for n, s in shop_service.POINT_PACKS.items())


def test_ball_renamed_to_point_and_release():
    # v21 is the current release now; v20 stays in the changelog
    assert release.CHANGELOG[0]["version"] == release.VERSION_LABEL and "20.0" in [r["version"] for r in release.CHANGELOG]
    for lang, word in (("uz", r"\b[Bb]all"), ("ru", r"\b[Бб]алл")):
        d = json.loads((LOCALES / f"{lang}.json").read_text(encoding="utf-8"))
        left = [k for k, v in d.items() if isinstance(v, str) and re.search(word, v) and not k.startswith("notify_whats_new_v20")]
        assert not left, (lang, left[:5])
    for lang in ("uz", "ru", "en"):
        d = json.loads((LOCALES / f"{lang}.json").read_text(encoding="utf-8"))
        assert d["notify_whats_new_v20"] and d["app_shop_need_points"], lang
