"""v23: attendance (planner), the nearest exam, the bot's week / deadlines / attendance screens,
and moderators no longer open chats (only admins)."""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from app.core.text import TASHKENT_TZ
from tests.test_webapp import H, make_web, register

ROOT = Path(__file__).resolve().parents[1]
LOCALES = {lang: json.loads((ROOT / "app/localization/locales" / f"{lang}.json").read_text(encoding="utf-8"))
           for lang in ("uz", "ru", "en")}
ADMIN = 777


# ------------------------------------------------------------------ chats: admins only

def test_only_admins_open_chats(tmp_path):
    from app.services import admin_service

    perms = admin_service.PERMISSIONS
    assert "chats" not in perms[admin_service.ROLE_MODERATOR] and "chats" in perms[admin_service.ROLE_ADMIN]
    assert "premium" in perms[admin_service.ROLE_MODERATOR]  # the rest of the moderator's work stays
    app, _ = make_web(tmp_path, admin_ids=str(ADMIN))
    with TestClient(app) as client:
        register(client, ADMIN)
        target = register(client, 5)
        moderator = register(client, 6)
        r = client.post(f"/api/admin/users/{moderator['id']}/role", headers=H(ADMIN), json={"role": "moderator"})
        assert r.status_code == 200, r.text
        assert client.get(f"/api/admin/users/{target['id']}/chats", headers=H(6)).status_code == 403
        assert client.get("/api/admin/chats", headers=H(6)).status_code == 403
        assert client.get(f"/api/admin/users/{target['id']}/chats", headers=H(ADMIN)).status_code == 200
    for lang, d in LOCALES.items():  # the privacy text says so too
        assert "(v17)" in d["privacy"], lang
    assert "faqat administratorlar" in LOCALES["uz"]["privacy"]


# ------------------------------------------------------------------ attendance

async def test_attendance_marks_summary_and_pending(session):
    from app.services import planner_service
    from app.services.errors import ServiceError
    from tests.conftest import make_user

    student = await make_user(session)
    other = await make_user(session)
    now = datetime(2026, 12, 16, 12, 0, tzinfo=TASHKENT_TZ)  # Wednesday, ISO week 51 (odd)
    math = await planner_service.add_class(session, student, {"subject": "Math", "weekday": 0, "starts": "09:00", "ends": "10:20"})
    phys = await planner_service.add_class(session, student, {"subject": "Physics", "weekday": 2, "starts": "13:00", "ends": "14:20"})
    await planner_service.add_class(session, student, {"subject": "Odd lab", "weekday": 1, "starts": "11:00", "ends": "12:20", "parity": "even"})

    async def mark(entry, day, status, who=student):
        return await planner_service.mark_attendance(session, who, {"entry_id": entry.id, "day": day, "status": status}, now)

    async def fails(code, *args, **kw):
        try:
            await mark(*args, **kw)
        except ServiceError as exc:
            assert exc.code == code, exc.code
        else:
            raise AssertionError("no error")

    assert await mark(math, "2026-12-14", "present") == "present"  # Monday
    assert await mark(math, "2026-12-07", "absent") == "absent"
    assert await mark(math, "2026-11-30", "excused") == "excused"
    await fails("att_no_class", math, "2026-12-15", "present")  # Tuesday: no Math
    await fails("att_not_started", phys, "2026-12-16", "present")  # today 13:00, it is 12:00
    await fails("att_bad_day", math, "2026-12-21", "present")  # the future
    await fails("att_bad_day", math, "2026-10-05", "present")  # too old
    await fails("att_bad_day", math, "14.12.2026", "present")
    await fails("not_found", math, "2026-12-14", "present", who=other)  # not the owner's class
    await fails("invalid", math, "2026-12-14", "late")

    data = await planner_service.attendance(session, student, now)
    by = {s["subject"]: s for s in data["subjects"]}
    assert by["Math"]["present"] == 1 and by["Math"]["absent"] == 1 and by["Math"]["excused"] == 1
    assert by["Math"]["absent_share"] == 50 and by["Math"]["level"] == "over"  # 50% >= 25%
    assert by["Physics"]["total"] == 0 and by["Physics"]["level"] == "ok"  # in the timetable, no marks yet
    assert data["subjects"][0]["subject"] == "Math"  # the subject that needs care comes first
    # pending: Physics of last Wednesday (09.12); Math 14.12 / 07.12 marked; Physics today not started
    pending = [(p["subject"], p["day"]) for p in data["pending"]]
    assert ("Physics", "2026-12-09") in pending and ("Math", "2026-12-14") not in pending
    assert ("Physics", "2026-12-16") not in pending and not any(s == "Odd lab" for s, _ in pending if _ == "2026-12-15")

    # changing and clearing a mark; the limit setting
    await mark(math, "2026-12-07", "excused")
    assert (await planner_service.attendance(session, student, now))["subjects"][0]["absent_share"] == 0
    assert await mark(math, "2026-12-07", None) is None
    await planner_service.set_prefs(session, student, {"absence_limit": 0})
    assert all(s["level"] == "ok" for s in (await planner_service.attendance(session, student, now))["subjects"])
    try:
        await planner_service.set_prefs(session, student, {"absence_limit": 33})
    except ServiceError as exc:
        assert exc.code == "invalid"
    else:
        raise AssertionError("no error")

    # today's card carries the mark of a started class
    later = now.replace(hour=13, minute=30)
    await planner_service.mark_attendance(session, student, {"entry_id": phys.id, "day": "2026-12-16", "status": "present"}, later)
    today = await planner_service.today(session, student, later)
    assert [c["mark"] for c in today["classes"]] == ["present"]
    # the other student sees nothing of it
    assert (await planner_service.attendance(session, other, now))["subjects"] == []


def test_attendance_api_and_nearest_exam(tmp_path):
    app, _ = make_web(tmp_path)
    with TestClient(app) as client:
        register(client, 1)
        today = datetime.now(TASHKENT_TZ).date()
        r = client.post("/api/planner/classes/many", headers=H(1),
                        json={"subject": "History", "starts": "00:00", "ends": "00:30", "weekdays": list(range(7))})
        entries = r.json()["classes"]
        entry = next(c for c in entries if c["weekday"] == today.weekday())
        yesterday = today - timedelta(days=1)
        prev = next(c for c in entries if c["weekday"] == yesterday.weekday())
        assert client.post("/api/planner/attendance", headers=H(1),
                           json={"entry_id": prev["id"], "day": yesterday.isoformat(), "status": "absent"}).json()["status"] == "absent"
        assert client.post("/api/planner/attendance", headers=H(1),
                           json={"entry_id": entry["id"], "day": today.isoformat(), "status": "present"}).status_code == 200
        att = client.get("/api/planner/attendance", headers=H(1)).json()
        assert att["subjects"][0]["subject"] == "History" and att["summary"] == {"present": 1, "absent": 1, "excused": 0}
        assert att["limit"] == 25 and 25 in att["limits"]
        overview = client.get("/api/planner", headers=H(1)).json()
        assert overview["attendance"]["pending"] == att["pending_total"] and overview["attendance"]["warn"] == 1
        assert overview["prefs"]["absence_limit"] == 25
        assert client.post("/api/planner/prefs", headers=H(1), json={"absence_limit": 10}).json()["prefs"]["absence_limit"] == 10

        # the nearest exam (a regular assignment does not count)
        soon = (datetime.now(TASHKENT_TZ) + timedelta(days=5)).replace(microsecond=0).isoformat()
        later = (datetime.now(TASHKENT_TZ) + timedelta(days=9)).replace(microsecond=0).isoformat()
        client.post("/api/planner/tasks", headers=H(1), json={"title": "Essay", "kind": "assignment", "due_at": soon})
        client.post("/api/planner/tasks", headers=H(1), json={"title": "Final: Physics", "kind": "final", "due_at": later})
        exam = client.get("/api/planner", headers=H(1)).json()["today"]["exam"]
        assert exam["title"] == "Final: Physics" and exam["in_days"] in (8, 9, 10)
        assert client.get("/api/campus", headers=H(1)).json()["today"]["exam"]["title"] == "Final: Physics"


# ------------------------------------------------------------------ bot screens

async def test_bot_week_deadlines_and_attendance_screens(session):
    from app.bot.handlers import menu
    from app.bot.keyboards import inline
    from app.services import planner_service
    from tests.conftest import make_user

    student = await make_user(session)
    assert "Math" not in await menu.week_text(session, student, "uz")
    await planner_service.add_classes(session, student, {"subject": "Math <b>", "starts": "00:00", "ends": "00:40", "weekdays": list(range(7))})
    week = await menu.week_text(session, student, "uz")
    assert week.count("Math &lt;b&gt;") == 7 and "👈" in week

    text, markup = await menu.deadlines_view(session, student, "ru")
    assert text == LOCALES["ru"]["bot_deadlines_empty"]
    due = (datetime.now(TASHKENT_TZ) + timedelta(days=2)).isoformat()
    task = await planner_service.add_task(session, student, {"title": "Lab report", "kind": "assignment", "due_at": due})
    text, markup = await menu.deadlines_view(session, student, "en")
    assert "Lab report" in text and "days left" in text
    datas = [b.callback_data for row in markup.inline_keyboard for b in row if b.callback_data]
    assert f"pl:ldone:{task.id}" in datas

    text, markup = await menu.attendance_view(session, student, "uz")
    assert LOCALES["uz"]["bot_att_none"] in text
    datas = [b.callback_data for row in markup.inline_keyboard for b in row if b.callback_data]
    marks = [d for d in datas if d.startswith("at:")]
    assert marks and all(len(d.encode()) <= 64 for d in datas)
    assert re.fullmatch(r"at:\d+:\d{4}-\d{2}-\d{2}:[pa]", marks[0])

    home = [b.callback_data for row in inline.main_menu("uz", "https://example.org/app").inline_keyboard for b in row if b.callback_data]
    assert {"m:today", "m:week", "m:deadlines", "m:attendance"} <= set(home)


def test_texts_for_the_new_screens():
    js = (ROOT / "app/webapp/static/planner.js").read_text(encoding="utf-8")
    used = {k for k in re.findall(r"S\('(app_[a-z0-9_]+)'", js) if not k.endswith("_")}
    used |= {f"app_att_saved_{s}" for s in ("present", "absent", "excused")}
    used |= {f"app_att_warn_{s}" for s in ("near", "over")}
    bot = {"btn_week", "btn_attendance", "bot_week_title", "bot_deadlines_title", "bot_deadlines_empty", "bot_due_overdue",
           "bot_due_hours", "bot_due_days", "bot_att_title", "bot_att_line", "bot_att_none", "bot_att_limit",
           "bot_att_pending", "bot_exam_in", "bot_exam_today", "app_err_att_bad_day", "app_err_att_no_class",
           "app_err_att_not_started"} | {f"bot_att_saved_{s}" for s in ("present", "absent", "excused")}
    bot |= {f"cmd_{name}" for name in ("week", "deadlines", "attendance")}
    for lang, d in LOCALES.items():
        assert not [k for k in used | bot if not d.get(k)], lang
    html = (ROOT / "app/webapp/static/index.html").read_text(encoding="utf-8")
    versions = set(re.findall(r"\?v=(\d+)", html))
    assert len(versions) == 1 and int(versions.pop()) >= 26 and html.count("?v=") >= 40  # one bumped version for all
    support = (ROOT / "app/webapp/static/support.js").read_text(encoding="utf-8")
    assert "attendance:" in support and "openAttendance" in js
