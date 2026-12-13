"""v22 student planner: personal timetable, deadlines / exams and their bot reminders.

- Private to the owner: every query filters by user_id; nothing here is shown to others.
- Class times are Tashkent wall-clock ("HH:MM") + weekday (0 = Monday); "odd" / "even" entries
  happen only in odd / even ISO weeks (many timetables alternate).
- Reminders (run from the bot's maintenance loop, they respect the "system" notification switch):
    * a class: N minutes before it starts (N = 10/15/30/60, 0 = off; default 15), once per day;
    * a deadline: ~24 hours before and ~2 hours before (each once).
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.text import TASHKENT_TZ, clean_text
from app.database.base import utcnow
from app.database.models import (
    CLASS_KINDS,
    REMINDER_CHOICES,
    TASK_KINDS,
    WEEK_PARITY,
    PlannerPrefs,
    PlannerTask,
    TimetableEntry,
    User,
)
from app.services.errors import ServiceError

MAX_CLASSES = 80
MAX_OPEN_TASKS = 200
SUBJECT_MAX, ROOM_MAX, TEACHER_MAX, TITLE_MAX, NOTE_MAX = 80, 40, 80, 120, 1000
DONE_VISIBLE = timedelta(days=14)  # finished tasks stay in the list this long
TASK_FIRST, TASK_SECOND = timedelta(hours=24), timedelta(hours=2)
_HHMM = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


# ------------------------------------------------------------------ helpers

def now_local(now: datetime | None = None) -> datetime:
    return (now or utcnow()).astimezone(TASHKENT_TZ)


def _hhmm(value: object, code: str) -> str:
    text = str(value or "").strip()
    if len(text) == 4 and text[1] == ":":
        text = "0" + text  # "8:30"
    if not _HHMM.match(text):
        raise ServiceError(code, 400)
    return text


def _minutes(hhmm: str) -> int:
    return int(hhmm[:2]) * 60 + int(hhmm[3:])


def parity_of(day: date) -> str:
    return "odd" if day.isocalendar()[1] % 2 else "even"


def happens_on(entry: TimetableEntry, day: date) -> bool:
    return entry.weekday == day.weekday() and entry.parity in ("all", parity_of(day))


def _text(value: object, limit: int) -> str:
    return " ".join(clean_text(value or "", limit).split())[:limit]


def _parse_due(value: object) -> datetime:
    if not isinstance(value, str) or not value:
        raise ServiceError("task_bad_time", 400)
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ServiceError("task_bad_time", 400) from None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=TASHKENT_TZ)
    dt = dt.astimezone(timezone.utc)
    now = utcnow()
    if dt < now - timedelta(days=1) or dt > now + timedelta(days=400):
        raise ServiceError("task_bad_time", 400)
    return dt


# ------------------------------------------------------------------ cards

def class_card(e: TimetableEntry) -> dict:
    return {"id": e.id, "weekday": e.weekday, "starts": e.starts, "ends": e.ends, "subject": e.subject,
            "kind": e.kind, "room": e.room, "teacher": e.teacher, "parity": e.parity}


def task_card(t: PlannerTask) -> dict:
    return {"id": t.id, "title": t.title, "subject": t.subject, "kind": t.kind, "note": t.note,
            "due_at": t.due_at.isoformat(), "done": t.done}


# ------------------------------------------------------------------ preferences

async def prefs(session: AsyncSession, user: User) -> PlannerPrefs:
    row = await session.get(PlannerPrefs, user.id)
    if row is None:
        row = PlannerPrefs(user_id=user.id, class_reminder=15, task_reminders=True)
        session.add(row)
        await session.flush()
    return row


def prefs_card(p: PlannerPrefs) -> dict:
    return {"class_reminder": p.class_reminder, "task_reminders": p.task_reminders, "choices": list(REMINDER_CHOICES)}


async def set_prefs(session: AsyncSession, user: User, data: dict) -> PlannerPrefs:
    p = await prefs(session, user)
    if "class_reminder" in data:
        value = data.get("class_reminder")
        if value not in REMINDER_CHOICES or isinstance(value, bool):
            raise ServiceError("invalid", 400)
        p.class_reminder = int(value)
    if "task_reminders" in data:
        p.task_reminders = bool(data.get("task_reminders"))
    await session.commit()
    return p


# ------------------------------------------------------------------ timetable

def _class_fields(data: dict) -> dict:
    subject = _text(data.get("subject"), SUBJECT_MAX)
    if len(subject) < 2:
        raise ServiceError("class_subject", 400)
    weekday = data.get("weekday")
    if not isinstance(weekday, int) or isinstance(weekday, bool) or not 0 <= weekday <= 6:
        raise ServiceError("class_day", 400)
    starts = _hhmm(data.get("starts"), "class_time")
    ends = _hhmm(data.get("ends"), "class_time")
    if _minutes(ends) <= _minutes(starts):
        raise ServiceError("class_time", 400)
    kind = data.get("kind")
    parity = data.get("parity")
    return {
        "subject": subject, "weekday": weekday, "starts": starts, "ends": ends,
        "kind": kind if kind in CLASS_KINDS else "lecture",
        "room": _text(data.get("room"), ROOM_MAX),
        "teacher": _text(data.get("teacher"), TEACHER_MAX),
        "parity": parity if parity in WEEK_PARITY else "all",
    }


async def classes(session: AsyncSession, user: User) -> list[TimetableEntry]:
    return list((await session.execute(
        select(TimetableEntry).where(TimetableEntry.user_id == user.id)
        .order_by(TimetableEntry.weekday, TimetableEntry.starts)
    )).scalars())


async def _own_class(session: AsyncSession, user: User, entry_id: int) -> TimetableEntry:
    entry = await session.get(TimetableEntry, entry_id)
    if entry is None or entry.user_id != user.id:
        raise ServiceError("not_found", 404)
    return entry


async def add_class(session: AsyncSession, user: User, data: dict) -> TimetableEntry:
    count = await session.scalar(select(func.count(TimetableEntry.id)).where(TimetableEntry.user_id == user.id))
    if int(count or 0) >= MAX_CLASSES:
        raise ServiceError("class_limit", 429)
    entry = TimetableEntry(user_id=user.id, **_class_fields(data))
    session.add(entry)
    await session.commit()
    return entry


async def edit_class(session: AsyncSession, user: User, entry_id: int, data: dict) -> TimetableEntry:
    entry = await _own_class(session, user, entry_id)
    for key, value in _class_fields(data).items():
        setattr(entry, key, value)
    entry.last_reminded = None
    await session.commit()
    return entry


async def delete_class(session: AsyncSession, user: User, entry_id: int) -> None:
    entry = await _own_class(session, user, entry_id)
    await session.delete(entry)
    await session.commit()


async def clear_classes(session: AsyncSession, user: User) -> int:
    result = await session.execute(delete(TimetableEntry).where(TimetableEntry.user_id == user.id))
    await session.commit()
    return int(result.rowcount or 0)


# ------------------------------------------------------------------ tasks

def _task_fields(data: dict) -> dict:
    title = _text(data.get("title"), TITLE_MAX)
    if len(title) < 2:
        raise ServiceError("task_title", 400)
    kind = data.get("kind")
    return {
        "title": title,
        "subject": _text(data.get("subject"), SUBJECT_MAX),
        "kind": kind if kind in TASK_KINDS else "assignment",
        "note": clean_text(data.get("note") or "", NOTE_MAX)[:NOTE_MAX].strip(),
        "due_at": _parse_due(data.get("due_at")),
    }


def _initial_stage(due: datetime, now: datetime) -> int:
    """A task added less than 2 h / 24 h before its deadline skips the reminders already due."""
    left = due - now
    if left <= TASK_SECOND:
        return 2
    if left <= TASK_FIRST:
        return 1
    return 0


async def tasks(session: AsyncSession, user: User) -> list[PlannerTask]:
    since = utcnow() - DONE_VISIBLE
    rows = (await session.execute(
        select(PlannerTask).where(PlannerTask.user_id == user.id,
                                  (PlannerTask.done.is_(False)) | (PlannerTask.done_at >= since))
        .order_by(PlannerTask.done, PlannerTask.due_at)
    )).scalars()
    return list(rows)


async def _own_task(session: AsyncSession, user: User, task_id: int) -> PlannerTask:
    task = await session.get(PlannerTask, task_id)
    if task is None or task.user_id != user.id:
        raise ServiceError("not_found", 404)
    return task


async def add_task(session: AsyncSession, user: User, data: dict) -> PlannerTask:
    count = await session.scalar(select(func.count(PlannerTask.id)).where(
        PlannerTask.user_id == user.id, PlannerTask.done.is_(False)))
    if int(count or 0) >= MAX_OPEN_TASKS:
        raise ServiceError("task_limit", 429)
    fields = _task_fields(data)
    task = PlannerTask(user_id=user.id, done=False, remind_stage=_initial_stage(fields["due_at"], utcnow()), **fields)
    session.add(task)
    await session.commit()
    return task


async def edit_task(session: AsyncSession, user: User, task_id: int, data: dict) -> PlannerTask:
    task = await _own_task(session, user, task_id)
    fields = _task_fields(data)
    if fields["due_at"] != task.due_at:
        task.remind_stage = _initial_stage(fields["due_at"], utcnow())
    for key, value in fields.items():
        setattr(task, key, value)
    await session.commit()
    return task


async def set_done(session: AsyncSession, user: User, task_id: int, done: bool) -> PlannerTask:
    task = await _own_task(session, user, task_id)
    task.done = bool(done)
    task.done_at = utcnow() if task.done else None
    await session.commit()
    return task


async def delete_task(session: AsyncSession, user: User, task_id: int) -> None:
    task = await _own_task(session, user, task_id)
    await session.delete(task)
    await session.commit()


# ------------------------------------------------------------------ today / overview

async def today(session: AsyncSession, user: User, now: datetime | None = None) -> dict:
    """Today's classes (in order, with "now" / "next" marks) and the next open deadlines."""
    local = now_local(now)
    day = local.date()
    minute = local.hour * 60 + local.minute
    every = await classes(session, user)
    todays = [e for e in every if happens_on(e, day)]
    items = []
    next_marked = False
    for e in todays:
        card = class_card(e)
        if _minutes(e.starts) <= minute < _minutes(e.ends):
            card["state"] = "now"
        elif _minutes(e.starts) > minute and not next_marked:
            card["state"] = "next"
            next_marked = True
        elif _minutes(e.ends) <= minute:
            card["state"] = "done"
        else:
            card["state"] = "later"
        items.append(card)
    open_tasks = (await session.execute(
        select(PlannerTask).where(PlannerTask.user_id == user.id, PlannerTask.done.is_(False))
        .order_by(PlannerTask.due_at).limit(3)
    )).scalars()
    return {"date": day.isoformat(), "weekday": day.weekday(), "parity": parity_of(day), "has_classes": bool(every),
            "classes": items, "tasks": [task_card(t) for t in open_tasks]}


async def overview(session: AsyncSession, user: User) -> dict:
    p = await prefs(session, user)
    data = {
        "classes": [class_card(e) for e in await classes(session, user)],
        "tasks": [task_card(t) for t in await tasks(session, user)],
        "prefs": prefs_card(p),
        "today": await today(session, user),
        "options": {"class_kinds": list(CLASS_KINDS), "task_kinds": list(TASK_KINDS), "parity": list(WEEK_PARITY)},
    }
    await session.commit()  # the default preferences row, on the first visit
    return data


# ------------------------------------------------------------------ reminders (maintenance loop)

async def due_class_reminders(session: AsyncSession, now: datetime | None = None) -> list[tuple[int, TimetableEntry]]:
    """Classes starting within each owner's reminder window, not yet reminded today.
    Marks them reminded (commit) before returning, so a crash never sends twice."""
    local = now_local(now)
    day = local.date()
    today_iso = day.isoformat()
    minute = local.hour * 60 + local.minute
    rows = (await session.execute(
        select(TimetableEntry, PlannerPrefs.class_reminder)
        .outerjoin(PlannerPrefs, PlannerPrefs.user_id == TimetableEntry.user_id)
        .where(TimetableEntry.weekday == day.weekday(),
               (TimetableEntry.last_reminded.is_(None)) | (TimetableEntry.last_reminded != today_iso))
    )).all()
    due: list[tuple[int, TimetableEntry]] = []
    for entry, lead in rows:
        lead = 15 if lead is None else int(lead)
        if lead <= 0 or not happens_on(entry, day):
            continue
        left = _minutes(entry.starts) - minute
        if 0 < left <= lead:
            entry.last_reminded = today_iso
            due.append((entry.user_id, entry))
    if due:
        await session.commit()
    return due


async def due_task_reminders(session: AsyncSession, now: datetime | None = None) -> list[tuple[int, PlannerTask, int]]:
    """(user, task, stage): stage 1 = about a day left, 2 = about two hours left."""
    now = now or utcnow()
    rows = (await session.execute(
        select(PlannerTask, PlannerPrefs.task_reminders)
        .outerjoin(PlannerPrefs, PlannerPrefs.user_id == PlannerTask.user_id)
        .where(PlannerTask.done.is_(False), PlannerTask.remind_stage < 2,
               PlannerTask.due_at > now, PlannerTask.due_at <= now + TASK_FIRST)
    )).all()
    due: list[tuple[int, PlannerTask, int]] = []
    for task, enabled in rows:
        left = task.due_at - now
        stage = 2 if left <= TASK_SECOND else 1
        if stage <= task.remind_stage:
            continue
        task.remind_stage = stage
        if enabled is None or enabled:
            due.append((task.user_id, task, stage))
    if rows:
        await session.commit()
    return due


async def stats(session: AsyncSession) -> dict:
    users = await session.scalar(select(func.count(func.distinct(TimetableEntry.user_id))))
    entries = await session.scalar(select(func.count(TimetableEntry.id)))
    open_tasks = await session.scalar(select(func.count(PlannerTask.id)).where(PlannerTask.done.is_(False)))
    done_tasks = await session.scalar(select(func.count(PlannerTask.id)).where(PlannerTask.done.is_(True)))
    return {"timetable_users": int(users or 0), "classes": int(entries or 0),
            "open_tasks": int(open_tasks or 0), "done_tasks": int(done_tasks or 0)}
