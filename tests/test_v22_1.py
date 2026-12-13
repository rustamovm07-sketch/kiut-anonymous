"""v22.1: planner improvements (several days at once, study-week parity, sharing a timetable,
morning message, "Done" from the bot) and the lost & found board."""

from __future__ import annotations

import base64
import io
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app.core.text import TASHKENT_TZ
from tests.test_webapp import H, make_web, register


def _png() -> str:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (40, 30), (200, 30, 30)).save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode()


def test_several_days_share_and_import(tmp_path):
    app, _ = make_web(tmp_path)
    with TestClient(app) as client:
        for uid in (1, 2, 3):
            register(client, uid)
        base = {"subject": "Calculus", "starts": "08:30", "ends": "09:50", "kind": "lecture", "room": "A-112"}
        r = client.post("/api/planner/classes/many", headers=H(1), json={**base, "weekdays": [0, 3]})
        assert r.status_code == 200, r.text
        assert sorted(c["weekday"] for c in r.json()["classes"]) == [0, 3]
        assert client.post("/api/planner/classes/many", headers=H(1), json={**base, "weekdays": [9]}).json()["detail"] == "class_day"

        # nothing to share yet for user 2; user 1 shares
        assert client.post("/api/planner/share", headers=H(2), json={}).json()["detail"] == "share_empty"
        code = client.post("/api/planner/share", headers=H(1), json={}).json()["code"]
        assert len(code) == 8 and client.post("/api/planner/share", headers=H(1), json={}).json()["code"] == code

        preview = client.get(f"/api/planner/shared/{code[:4]}-{code[4:].lower()}", headers=H(2)).json()
        assert len(preview["classes"]) == 2 and all(c["id"] == 0 for c in preview["classes"])
        assert "user_id" not in str(preview) and "owner" not in str(preview)
        assert client.post(f"/api/planner/shared/{code}/import", headers=H(1), json={}).json()["detail"] == "share_own"

        client.post("/api/planner/classes", headers=H(2), json={**base, "subject": "Old", "weekday": 2})
        assert client.post(f"/api/planner/shared/{code}/import", headers=H(2), json={"replace": True}).json()["added"] == 2
        assert sorted(c["subject"] for c in client.get("/api/planner", headers=H(2)).json()["classes"]) == ["Calculus", "Calculus"]
        client.post(f"/api/planner/shared/{code}/import", headers=H(3), json={})
        assert len(client.get("/api/planner", headers=H(3)).json()["classes"]) == 2

        # a new code disables the old one; stopping disables sharing
        new = client.post("/api/planner/share", headers=H(1), json={"renew": True}).json()["code"]
        assert new != code and client.get(f"/api/planner/shared/{code}", headers=H(2)).json()["detail"] == "share_not_found"
        client.post("/api/planner/share", headers=H(1), json={"stop": True})
        assert client.get(f"/api/planner/shared/{new}", headers=H(2)).status_code == 404
        assert client.get("/api/planner/shared/../../x", headers=H(2)).status_code == 404


async def test_week_flip_upcoming_and_morning_digest(session):
    from app.services import planner_service
    from tests.conftest import make_user

    student = await make_user(session)
    monday = datetime(2026, 12, 14, 7, 5, tzinfo=TASHKENT_TZ)  # ISO week 51 = odd
    await planner_service.add_class(session, student, {"subject": "Odd only", "weekday": 0, "starts": "09:00", "ends": "10:20", "parity": "odd"})
    await planner_service.add_class(session, student, {"subject": "Tuesday", "weekday": 1, "starts": "10:00", "ends": "11:20"})
    assert [c["subject"] for c in (await planner_service.today(session, student, monday))["classes"]] == ["Odd only"]

    # the student says "this week is even" -> the odd-only class disappears today
    await planner_service.set_prefs(session, student, {"this_week": "even"} if planner_service.parity_of(
        datetime.now(TASHKENT_TZ).date()) == "odd" else {"this_week": "odd"})
    today = await planner_service.today(session, student, monday)
    assert today["classes"] == [] and today["parity"] == "even"
    assert today["upcoming"]["in_days"] == 1 and today["upcoming"]["first"]["subject"] == "Tuesday"

    # morning message: Tuesday 07:05, once
    tuesday = monday + timedelta(days=1)
    assert await planner_service.due_morning_digests(session, tuesday.replace(hour=6)) == []
    sent = await planner_service.due_morning_digests(session, tuesday)
    assert [(uid, [e.subject for e in items]) for uid, items, _ in sent] == [(student.id, ["Tuesday"])]
    assert await planner_service.due_morning_digests(session, tuesday + timedelta(minutes=30)) == []
    # switched off -> nothing
    await planner_service.set_prefs(session, student, {"morning_digest": False})
    assert await planner_service.due_morning_digests(session, tuesday + timedelta(days=7)) == []


async def test_done_from_the_bot_only_for_the_owner(session):
    from app.database.base import utcnow
    from app.services import planner_service
    from tests.conftest import make_user

    owner, other = await make_user(session), await make_user(session)
    task = await planner_service.add_task(session, owner, {"title": "Essay", "due_at": (utcnow() + timedelta(days=2)).isoformat()})
    assert await planner_service.done_by_owner(session, other, task.id) is None
    assert (await planner_service.done_by_owner(session, owner, task.id)).done is True


def test_lost_and_found_board(tmp_path):
    from types import SimpleNamespace

    sent: list[tuple] = []
    notifier = SimpleNamespace(user=lambda uid, key, **kw: sent.append((uid, key)))
    app, _ = make_web(tmp_path, notifier=notifier)
    with TestClient(app) as client:
        for uid in (1, 2, 3):
            register(client, uid)
        today = datetime.now(TASHKENT_TZ).date().isoformat()
        lost = client.post("/api/market", headers=H(1), json={
            "category": "lost", "title": "Qora hamyon", "description": "Ichida talaba kartasi bor", "place": "Kutubxona",
            "happened_on": today, "price": 50000, "photo": _png()})
        assert lost.status_code == 200, lost.text
        lid = lost.json()["id"]
        mine = client.get("/api/market/mine?lf=1", headers=H(1)).json()["items"]
        assert mine[0]["price"] is None and mine[0]["place"] == "Kutubxona" and mine[0]["photo"].startswith("/media/market/")
        assert client.get(mine[0]["photo"]).status_code == 200
        assert client.get("/api/market/mine?lf=0", headers=H(1)).json()["items"] == []

        # bad dates; phone numbers stay blocked in the place too
        future = (datetime.now(TASHKENT_TZ).date() + timedelta(days=2)).isoformat()
        assert client.post("/api/market", headers=H(2), json={"category": "found", "title": "Kalit", "happened_on": future}).json()["detail"] == "lf_bad_date"
        assert client.post("/api/market", headers=H(2), json={"category": "found", "title": "Kalit", "place": "+998 90 123 45 67"}).json()["detail"] == "market_no_phone"

        # someone finds a similar wallet -> the owner of the lost post is told
        found = client.post("/api/market", headers=H(2), json={"category": "found", "title": "Hamyon topdim", "place": "Kutubxona"})
        assert found.json()["matches"] == 1 and (1, "notify_lf_match_found") in sent
        sim = client.get(f"/api/market/{lid}/similar", headers=H(3)).json()["items"]
        assert [s["title"] for s in sim] == ["Hamyon topdim"]

        # boards: lost & found is separate from the market
        client.post("/api/market", headers=H(3), json={"category": "books", "title": "Calculus kitobi", "price": 1000})
        assert {x["category"] for x in client.get("/api/market", headers=H(3)).json()["items"]} == {"books"}
        assert {x["category"] for x in client.get("/api/market?category=lf", headers=H(3)).json()["items"]} == {"lost", "found"}
        assert [x["title"] for x in client.get("/api/market?category=found", headers=H(3)).json()["items"]] == ["Hamyon topdim"]

        # photo: only the owner can change it; removing deletes it
        assert client.post(f"/api/market/{lid}/photo", headers=H(2), json={"image": _png()}).status_code == 404
        assert client.post(f"/api/market/{lid}/photo", headers=H(1), json={"image": None}).json()["photo"] is None
        assert client.get(mine[0]["photo"]).status_code == 404
