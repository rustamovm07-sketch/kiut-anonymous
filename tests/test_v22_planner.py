"""v22: student planner (private timetable, deadlines, reminders), official look (theme), the new
bot home menu and the role-aware staff panel."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from app.core.text import TASHKENT_TZ
from tests.test_webapp import H, make_web, register

ADMIN = 900
ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "app" / "webapp" / "static"
LOCALES = ROOT / "app" / "localization" / "locales"


def _local(dt: datetime) -> str:
    return dt.astimezone(TASHKENT_TZ).strftime("%Y-%m-%dT%H:%M")


def test_timetable_and_tasks_are_private_and_validated(tmp_path):
    app, _ = make_web(tmp_path)
    with TestClient(app) as client:
        register(client, 1)
        register(client, 2)
        base = {"subject": "Data Structures", "weekday": 0, "starts": "08:30", "ends": "09:50", "kind": "lecture", "room": "B-304"}
        assert client.post("/api/planner/classes", headers=H(1), json={**base, "ends": "08:00"}).json()["detail"] == "class_time"
        assert client.post("/api/planner/classes", headers=H(1), json={**base, "weekday": 9}).json()["detail"] == "class_day"
        assert client.post("/api/planner/classes", headers=H(1), json={**base, "subject": "x"}).json()["detail"] == "class_subject"
        r = client.post("/api/planner/classes", headers=H(1), json={**base, "starts": "8:30"})
        assert r.status_code == 200, r.text
        cid = r.json()["class"]["id"]
        assert r.json()["class"]["starts"] == "08:30"

        due = _local(datetime.now(timezone.utc) + timedelta(days=3))
        r = client.post("/api/planner/tasks", headers=H(1), json={"title": "Lab report 3", "kind": "assignment", "due_at": due})
        assert r.status_code == 200, r.text
        tid = r.json()["task"]["id"]

        mine = client.get("/api/planner", headers=H(1)).json()
        assert [c["id"] for c in mine["classes"]] == [cid] and [t["id"] for t in mine["tasks"]] == [tid]
        assert mine["prefs"]["class_reminder"] == 15

        # someone else sees nothing and cannot touch the rows
        other = client.get("/api/planner", headers=H(2)).json()
        assert other["classes"] == [] and other["tasks"] == []
        assert client.post(f"/api/planner/classes/{cid}/delete", headers=H(2), json={}).status_code == 404
        assert client.post(f"/api/planner/tasks/{tid}/done", headers=H(2), json={"done": True}).status_code == 404

        r = client.post(f"/api/planner/tasks/{tid}/done", headers=H(1), json={"done": True})
        assert r.json()["task"]["done"] is True
        assert client.post("/api/planner/prefs", headers=H(1), json={"class_reminder": 7}).status_code == 400
        assert client.post("/api/planner/prefs", headers=H(1), json={"class_reminder": 30}).json()["prefs"]["class_reminder"] == 30
        assert "today" in client.get("/api/campus", headers=H(1)).json()
        # unregistered people cannot use it
        client.post("/api/bootstrap", headers=H(77), json={})
        assert client.get("/api/planner", headers=H(77)).status_code == 403


async def test_class_and_task_reminders_are_sent_once(session):
    from app.services import planner_service
    from tests.conftest import make_user

    student = await make_user(session)
    now = datetime(2026, 12, 14, 8, 20, tzinfo=TASHKENT_TZ)  # Monday 08:20 Tashkent (ISO week 51: odd)
    for subject, starts, parity in (("Math", "08:30", "all"), ("Physics", "08:30", "even"), ("Later", "11:00", "all")):
        await planner_service.add_class(session, student, {"subject": subject, "weekday": 0, "starts": starts,
                                                           "ends": "09:50" if starts == "08:30" else "12:20", "parity": parity})
    due = await planner_service.due_class_reminders(session, now)
    assert [e.subject for _, e in due] == ["Math"]  # 10 min before; "even" weeks skipped; 11:00 too far
    assert await planner_service.due_class_reminders(session, now) == []  # once per day

    # reminders switched off
    await planner_service.set_prefs(session, student, {"class_reminder": 0})
    assert await planner_service.due_class_reminders(session, now.replace(hour=10, minute=55)) == []

    # deadlines: a day before, then two hours before
    from app.database.base import utcnow

    await planner_service.add_task(session, student, {"title": "Exam", "kind": "exam",
                                                      "due_at": (utcnow() + timedelta(hours=30)).isoformat()})
    assert await planner_service.due_task_reminders(session) == []
    first = await planner_service.due_task_reminders(session, utcnow() + timedelta(hours=7))
    assert [stage for _, _, stage in first] == [1]
    second = await planner_service.due_task_reminders(session, utcnow() + timedelta(hours=29))
    assert [stage for _, _, stage in second] == [2]
    assert await planner_service.due_task_reminders(session, utcnow() + timedelta(hours=29, minutes=30)) == []


async def test_today_marks_now_and_next(session):
    from app.services import planner_service
    from tests.conftest import make_user

    student = await make_user(session)
    for starts, ends in (("08:30", "09:50"), ("10:00", "11:20"), ("11:30", "12:50")):
        await planner_service.add_class(session, student, {"subject": "S " + starts, "weekday": 0, "starts": starts, "ends": ends})
    data = await planner_service.today(session, student, datetime(2026, 12, 14, 10, 15, tzinfo=TASHKENT_TZ))
    assert [c["state"] for c in data["classes"]] == ["done", "now", "next"] and data["has_classes"]


def test_official_look_and_planner_assets():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    assert "kiut.css" in html and "planner.js" in html and "planner.css" in html
    css = (STATIC / "kiut.css").read_text(encoding="utf-8")
    assert "#0096DB" in css and '[data-theme="light"]' in css
    styles = (STATIC / "styles.css").read_text(encoding="utf-8")
    assert "--primary: #0096DB" in styles
    for lang in ("uz", "ru", "en"):
        d = json.loads((LOCALES / f"{lang}.json").read_text(encoding="utf-8"))
        for key in ("app_set_theme", "app_theme_light", "app_pl_title", "notify_class_soon", "notify_task_day",
                    "btn_today", "btn_staff_panel", "panel_title", "panel_stats", "app_link_cabinet", "app_day_6",
                    "app_month_11", "cmd_today", "cmd_admin"):
            assert d.get(key), (lang, key)


def test_bot_home_menu_and_staff_panel_by_role():
    from app.bot.keyboards import inline
    from app.services.admin_service import PERMISSIONS

    def callbacks(markup):
        return [b.callback_data for row in markup.inline_keyboard for b in row if b.callback_data]

    home = inline.main_menu("uz", "https://example.org/app", staff=False)
    assert "m:today" in callbacks(home) and not any(c.startswith("pn:") for c in callbacks(home))
    assert any(c.startswith("pn:home") for c in callbacks(inline.main_menu("uz", "https://example.org/app", staff=True)))

    counts = {"reports": 2, "support": 1, "voice": 3, "events": 1, "pending": 4}
    organizer = callbacks(inline.panel_home("uz", "", PERMISSIONS["organizer"], counts))
    assert any(c.startswith("pn:events") for c in organizer)
    assert not any(c.startswith(("pn:reports", "pn:find", "pn:stats", "pn:voice")) for c in organizer)
    viewer = callbacks(inline.panel_home("uz", "", PERMISSIONS["uni_viewer"], counts))
    assert any(c.startswith("pn:voice") for c in viewer) and not any(c.startswith("pn:events") for c in viewer)
    moderator = callbacks(inline.panel_home("uz", "", PERMISSIONS["moderator"], counts))
    for action in ("stats", "reports", "support", "voice", "events", "find"):
        assert any(c.startswith("pn:" + action) for c in moderator), action
    # moderators cannot ban permanently from the user card; admins can
    mod_user = callbacks(inline.panel_user("uz", 5, False, PERMISSIONS["moderator"]))
    adm_user = callbacks(inline.panel_user("uz", 5, False, PERMISSIONS["admin"]))
    assert not any(c.endswith(":perm") for c in mod_user) and any(c.endswith(":perm") for c in adm_user)


def test_start_language_follows_telegram():
    from app.services.user_service import start_language

    assert start_language("ru") == "ru" and start_language("uz") == "uz" and start_language("en-GB") == "en"
    assert start_language("de") == "en" and start_language(None) == "en"


async def test_throttling_never_warns_inside_groups():
    from aiogram.types import Chat, Message, User as TgUser

    from app.bot.middlewares.throttling import ThrottlingMiddleware
    from app.core.security import MemoryRateLimiter

    mw = ThrottlingMiddleware(MemoryRateLimiter(), message_limit=1, callback_limit=1, window=60)
    sent: list[str] = []

    async def handler(event, data):
        return "ok"

    def message(chat_type: str) -> Message:
        msg = Message(message_id=1, date=datetime.now(timezone.utc), chat=Chat(id=-100 if chat_type != "private" else 5, type=chat_type),
                      from_user=TgUser(id=5, is_bot=False, first_name="A"), text="hi")
        return msg

    group_msg = message("supergroup")
    async def fake_answer(*args, **kwargs):  # noqa: E306
        sent.append("warn")
    object.__setattr__(group_msg, "answer", fake_answer)
    assert await mw(handler, group_msg, {}) == "ok"
    assert await mw(handler, group_msg, {}) is None  # over the limit: dropped ...
    assert sent == []  # ... without a warning posted into the group
