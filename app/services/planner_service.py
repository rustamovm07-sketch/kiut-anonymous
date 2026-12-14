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
    ABSENCE_LIMITS,
    ATTENDANCE_STATUSES,
    CLASS_KINDS,
    REMINDER_CHOICES,
    TASK_KINDS,
    WEEK_PARITY,
    AttendanceMark,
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


def parity_of(day: date, flip: bool = False) -> str:
    """Odd / even study week. ISO weeks by default; `flip` (the student's own setting) swaps them,
    because the university counts weeks from the semester start."""
    odd = bool(day.isocalendar()[1] % 2) != bool(flip)
    return "odd" if odd else "even"


def happens_on(entry: TimetableEntry, day: date, flip: bool = False) -> bool:
    return entry.weekday == day.weekday() and entry.parity in ("all", parity_of(day, flip))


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
    return {"class_reminder": p.class_reminder, "task_reminders": p.task_reminders,
            "morning_digest": bool(p.morning_digest), "week_flip": bool(p.week_flip),
            "shared": bool(p.share_code), "choices": list(REMINDER_CHOICES),
            "absence_limit": _limit_of(p), "absence_limits": list(ABSENCE_LIMITS)}


def _limit_of(p: PlannerPrefs | None) -> int:
    value = p.absence_limit if p is not None else None
    return int(value) if value in ABSENCE_LIMITS else 25


async def _flip_of(session: AsyncSession, user: User) -> bool:
    row = await session.get(PlannerPrefs, user.id)
    return bool(row.week_flip) if row is not None else False


async def set_prefs(session: AsyncSession, user: User, data: dict) -> PlannerPrefs:
    p = await prefs(session, user)
    if "class_reminder" in data:
        value = data.get("class_reminder")
        if value not in REMINDER_CHOICES or isinstance(value, bool):
            raise ServiceError("invalid", 400)
        p.class_reminder = int(value)
    if "task_reminders" in data:
        p.task_reminders = bool(data.get("task_reminders"))
    if "morning_digest" in data:
        p.morning_digest = bool(data.get("morning_digest"))
    if "absence_limit" in data:
        value = data.get("absence_limit")
        if value not in ABSENCE_LIMITS or isinstance(value, bool):
            raise ServiceError("invalid", 400)
        p.absence_limit = int(value)
    if "this_week" in data:
        # "This week is odd / even" - store whether the ISO parity has to be swapped.
        week = data.get("this_week")
        if week not in ("odd", "even"):
            raise ServiceError("invalid", 400)
        p.week_flip = parity_of(now_local().date()) != week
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


async def add_classes(session: AsyncSession, user: User, data: dict) -> list[TimetableEntry]:
    """The same class on several days at once (`weekdays`: [0, 2, 4])."""
    days = data.get("weekdays")
    if not isinstance(days, list) or not days or len(days) > 7:
        raise ServiceError("class_day", 400)
    days = sorted({d for d in days if isinstance(d, int) and not isinstance(d, bool)})
    rows = [_class_fields({**data, "weekday": d}) for d in days]  # validates each day (0..6)
    if not rows:
        raise ServiceError("class_day", 400)
    count = await session.scalar(select(func.count(TimetableEntry.id)).where(TimetableEntry.user_id == user.id))
    if int(count or 0) + len(rows) > MAX_CLASSES:
        raise ServiceError("class_limit", 429)
    entries = [TimetableEntry(user_id=user.id, **fields) for fields in rows]
    session.add_all(entries)
    await session.commit()
    return entries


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
    flip = await _flip_of(session, user)
    every = await classes(session, user)
    todays = [e for e in every if happens_on(e, day, flip)]
    marks = await _marks_on(session, user, [day.isoformat()]) if todays else {}
    items = []
    next_marked = False
    for e in todays:
        card = class_card(e)
        card["mark"] = marks.get((day.isoformat(), e.starts, e.subject))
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
    # When today is over (or free): the next day with classes, so the card is never empty.
    upcoming = None
    if every and not any(c["state"] in ("now", "next", "later") for c in items):
        for ahead in range(1, 8):
            other = day + timedelta(days=ahead)
            first = next((e for e in every if happens_on(e, other, flip)), None)
            if first is not None:
                upcoming = {"in_days": ahead, "weekday": other.weekday(), "date": other.isoformat(),
                            "count": sum(1 for e in every if happens_on(e, other, flip)), "first": class_card(first)}
                break
    return {"date": day.isoformat(), "weekday": day.weekday(), "parity": parity_of(day, flip), "has_classes": bool(every),
            "classes": items, "upcoming": upcoming, "tasks": [task_card(t) for t in open_tasks],
            "exam": await next_exam(session, user, now)}


EXAM_KINDS = ("exam", "midterm", "final")
EXAM_HORIZON = timedelta(days=60)


async def next_exam(session: AsyncSession, user: User, now: datetime | None = None) -> dict | None:
    """v23: the nearest open exam (exam / midterm / final) in the next 60 days, with a day count."""
    moment = now or utcnow()
    task = (await session.execute(
        select(PlannerTask).where(PlannerTask.user_id == user.id, PlannerTask.done.is_(False),
                                  PlannerTask.kind.in_(EXAM_KINDS), PlannerTask.due_at >= moment,
                                  PlannerTask.due_at <= moment + EXAM_HORIZON)
        .order_by(PlannerTask.due_at).limit(1)
    )).scalar_one_or_none()
    if task is None:
        return None
    days = (now_local(task.due_at).date() - now_local(moment).date()).days
    return {**task_card(task), "in_days": days}


async def overview(session: AsyncSession, user: User) -> dict:
    p = await prefs(session, user)
    data = {
        "classes": [class_card(e) for e in await classes(session, user)],
        "tasks": [task_card(t) for t in await tasks(session, user)],
        "prefs": prefs_card(p),
        "today": await today(session, user),
        "attendance": await _attendance_badge(session, user),
        "options": {"class_kinds": list(CLASS_KINDS), "task_kinds": list(TASK_KINDS), "parity": list(WEEK_PARITY)},
    }
    await session.commit()  # the default preferences row, on the first visit
    return data


# ------------------------------------------------------------------ v23 attendance

ATTENDANCE_BACK_DAYS = 30  # a class can be marked up to this many days later
PENDING_DAYS = 14  # unmarked classes of the last two weeks are offered for marking
PENDING_LIMIT = 30


def _day(value: object) -> date:
    try:
        return date.fromisoformat(str(value or ""))
    except ValueError:
        raise ServiceError("att_bad_day", 400) from None


async def _marks_on(session: AsyncSession, user: User, days: list[str]) -> dict[tuple[str, str, str], str]:
    rows = (await session.execute(
        select(AttendanceMark).where(AttendanceMark.user_id == user.id, AttendanceMark.day.in_(days))
    )).scalars()
    return {(m.day, m.starts, m.subject): m.status for m in rows}


async def mark_attendance(session: AsyncSession, user: User, data: dict, now: datetime | None = None) -> str | None:
    """Mark one class of the timetable on a day: present / absent / excused, or None to clear.

    Only a day when that class really happens (weekday + odd / even week), not in the future and
    at most 30 days back; today's class only once it has started."""
    entry = await _own_class(session, user, data.get("entry_id") if isinstance(data.get("entry_id"), int) else 0)
    status = data.get("status")
    if status is not None and status not in ATTENDANCE_STATUSES:
        raise ServiceError("invalid", 400)
    local = now_local(now)
    day = _day(data.get("day"))
    if not local.date() - timedelta(days=ATTENDANCE_BACK_DAYS) <= day <= local.date():
        raise ServiceError("att_bad_day", 400)
    if not happens_on(entry, day, await _flip_of(session, user)):
        raise ServiceError("att_no_class", 400)
    if day == local.date() and local.hour * 60 + local.minute < _minutes(entry.starts):
        raise ServiceError("att_not_started", 400)
    row = (await session.execute(select(AttendanceMark).where(
        AttendanceMark.user_id == user.id, AttendanceMark.day == day.isoformat(),
        AttendanceMark.starts == entry.starts, AttendanceMark.subject == entry.subject))).scalar_one_or_none()
    if status is None:
        if row is not None:
            await session.delete(row)
    elif row is None:
        session.add(AttendanceMark(user_id=user.id, subject=entry.subject, day=day.isoformat(),
                                   starts=entry.starts, status=status))
    else:
        row.status = status
    await session.commit()
    return status


def _subject_card(subject: str, counts: dict[str, int], limit: int) -> dict:
    present, absent, excused = counts.get("present", 0), counts.get("absent", 0), counts.get("excused", 0)
    counted = present + absent
    share = round(absent * 100 / counted) if counted else 0
    level = "ok"
    if limit and counted and share >= limit:
        level = "over"
    elif limit and counted and share >= max(1, limit - 5):
        level = "near"
    return {"subject": subject, "present": present, "absent": absent, "excused": excused,
            "total": counted + excused, "absent_share": share, "level": level}


async def attendance(session: AsyncSession, user: User, now: datetime | None = None) -> dict:
    """Per subject: present / missed / excused and the missed share (with a warning level), plus the
    classes of the last two weeks that are not marked yet (newest first)."""
    p = await session.get(PlannerPrefs, user.id)
    limit = _limit_of(p)
    rows = (await session.execute(
        select(AttendanceMark.subject, AttendanceMark.status, func.count(AttendanceMark.id))
        .where(AttendanceMark.user_id == user.id)
        .group_by(AttendanceMark.subject, AttendanceMark.status)
    )).all()
    per: dict[str, dict[str, int]] = {}
    for subject, status, n in rows:
        per.setdefault(subject, {})[status] = int(n)
    every = await classes(session, user)
    for e in every:  # subjects of the timetable appear even before the first mark
        per.setdefault(e.subject, {})
    subjects = sorted((_subject_card(s, c, limit) for s, c in per.items()),
                      key=lambda x: ({"over": 0, "near": 1, "ok": 2}[x["level"]], -x["absent_share"], x["subject"].lower()))

    local = now_local(now)
    flip = bool(p.week_flip) if p is not None else False
    minute = local.hour * 60 + local.minute
    days = [local.date() - timedelta(days=back) for back in range(PENDING_DAYS)]
    marks = await _marks_on(session, user, [d.isoformat() for d in days]) if every else {}
    pending = []
    for d in days:
        for e in reversed([e for e in every if happens_on(e, d, flip)]):
            if d == local.date() and _minutes(e.starts) > minute:
                continue  # not started yet
            if (d.isoformat(), e.starts, e.subject) in marks:
                continue
            pending.append({"entry_id": e.id, "day": d.isoformat(), "weekday": d.weekday(), "starts": e.starts,
                            "ends": e.ends, "subject": e.subject, "kind": e.kind, "today": d == local.date()})
    summary = {"present": sum(s["present"] for s in subjects), "absent": sum(s["absent"] for s in subjects),
               "excused": sum(s["excused"] for s in subjects)}
    return {"limit": limit, "limits": list(ABSENCE_LIMITS), "subjects": subjects, "summary": summary,
            "pending": pending[:PENDING_LIMIT], "pending_total": len(pending)}


async def _attendance_badge(session: AsyncSession, user: User) -> dict:
    """For the planner hub tile: how many classes wait for a mark, how many subjects need care."""
    data = await attendance(session, user)
    return {"pending": data["pending_total"], "warn": sum(1 for s in data["subjects"] if s["level"] != "ok")}


# ------------------------------------------------------------------ sharing with classmates

SHARE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O, 1/I: codes are read aloud too
SHARE_LEN = 8
_SHARE_RE = re.compile(rf"^[{SHARE_ALPHABET}]{{{SHARE_LEN}}}$")


def normalize_code(value: object) -> str:
    code = re.sub(r"[\s-]", "", str(value or "")).upper()
    return code if _SHARE_RE.match(code) else ""


async def share(session: AsyncSession, user: User, renew: bool = False) -> str:
    """The owner's share code (created on first use). Only the classes are shared - never who."""
    import secrets

    if not await session.scalar(select(func.count(TimetableEntry.id)).where(TimetableEntry.user_id == user.id)):
        raise ServiceError("share_empty", 400)
    p = await prefs(session, user)
    if p.share_code and not renew:
        return p.share_code
    for _ in range(10):
        code = "".join(secrets.choice(SHARE_ALPHABET) for _ in range(SHARE_LEN))
        if not await session.scalar(select(func.count()).select_from(PlannerPrefs).where(PlannerPrefs.share_code == code)):
            p.share_code = code
            await session.commit()
            return code
    raise ServiceError("invalid", 500)


async def stop_sharing(session: AsyncSession, user: User) -> None:
    p = await prefs(session, user)
    p.share_code = None
    await session.commit()


async def _shared_owner(session: AsyncSession, code: object) -> int:
    code = normalize_code(code)
    owner = await session.scalar(select(PlannerPrefs.user_id).where(PlannerPrefs.share_code == code)) if code else None
    if owner is None:
        raise ServiceError("share_not_found", 404)
    return int(owner)


async def shared_preview(session: AsyncSession, code: object) -> dict:
    owner = await _shared_owner(session, code)
    rows = (await session.execute(
        select(TimetableEntry).where(TimetableEntry.user_id == owner)
        .order_by(TimetableEntry.weekday, TimetableEntry.starts)
    )).scalars()
    return {"code": normalize_code(code), "classes": [class_card(e) | {"id": 0} for e in rows]}


async def import_shared(session: AsyncSession, user: User, code: object, replace: bool) -> int:
    """Copy a classmate's timetable into mine (replace mine, or add to it)."""
    owner = await _shared_owner(session, code)
    if owner == user.id:
        raise ServiceError("share_own", 400)
    source = (await session.execute(select(TimetableEntry).where(TimetableEntry.user_id == owner))).scalars().all()
    mine = 0 if replace else int(await session.scalar(
        select(func.count(TimetableEntry.id)).where(TimetableEntry.user_id == user.id)) or 0)
    if mine + len(source) > MAX_CLASSES:
        raise ServiceError("class_limit", 429)
    if replace:
        await session.execute(delete(TimetableEntry).where(TimetableEntry.user_id == user.id))
    for e in source:
        session.add(TimetableEntry(user_id=user.id, weekday=e.weekday, starts=e.starts, ends=e.ends, subject=e.subject,
                                   kind=e.kind, room=e.room, teacher=e.teacher, parity=e.parity))
    # same group, same study weeks: take the owner's week setting too
    owner_prefs = await session.get(PlannerPrefs, owner)
    if owner_prefs is not None:
        (await prefs(session, user)).week_flip = owner_prefs.week_flip
    await session.commit()
    return len(source)


# ------------------------------------------------------------------ reminders (maintenance loop)

async def due_class_reminders(session: AsyncSession, now: datetime | None = None) -> list[tuple[int, TimetableEntry]]:
    """Classes starting within each owner's reminder window, not yet reminded today.
    Marks them reminded (commit) before returning, so a crash never sends twice."""
    local = now_local(now)
    day = local.date()
    today_iso = day.isoformat()
    minute = local.hour * 60 + local.minute
    rows = (await session.execute(
        select(TimetableEntry, PlannerPrefs.class_reminder, PlannerPrefs.week_flip)
        .outerjoin(PlannerPrefs, PlannerPrefs.user_id == TimetableEntry.user_id)
        .where(TimetableEntry.weekday == day.weekday(),
               (TimetableEntry.last_reminded.is_(None)) | (TimetableEntry.last_reminded != today_iso))
    )).all()
    due: list[tuple[int, TimetableEntry]] = []
    for entry, lead, flip in rows:
        lead = 15 if lead is None else int(lead)
        if lead <= 0 or not happens_on(entry, day, bool(flip)):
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


DIGEST_FROM, DIGEST_UNTIL = 7 * 60, 10 * 60  # Tashkent minutes: send between 07:00 and 10:00


async def due_morning_digests(session: AsyncSession, now: datetime | None = None) -> list[tuple[int, list[TimetableEntry], list[PlannerTask]]]:
    """Once a day, from 07:00: today's classes (+ deadlines within 48 h) for students who have
    classes today and kept the morning message on. Marked before returning (never twice)."""
    local = now_local(now)
    minute = local.hour * 60 + local.minute
    if not DIGEST_FROM <= minute < DIGEST_UNTIL:
        return []
    day = local.date()
    today_iso = day.isoformat()
    prefs_rows = (await session.execute(
        select(PlannerPrefs).where(PlannerPrefs.morning_digest.is_(True),
                                   (PlannerPrefs.digest_sent.is_(None)) | (PlannerPrefs.digest_sent != today_iso))
    )).scalars().all()
    if not prefs_rows:
        return []
    by_user = {p.user_id: p for p in prefs_rows}
    entries = (await session.execute(
        select(TimetableEntry).where(TimetableEntry.user_id.in_(list(by_user)), TimetableEntry.weekday == day.weekday())
        .order_by(TimetableEntry.starts)
    )).scalars().all()
    todays: dict[int, list[TimetableEntry]] = {}
    for e in entries:
        if happens_on(e, day, bool(by_user[e.user_id].week_flip)):
            todays.setdefault(e.user_id, []).append(e)
    soon = utcnow() + timedelta(hours=48) if now is None else now + timedelta(hours=48)
    out = []
    for uid, items in todays.items():
        by_user[uid].digest_sent = today_iso
        tasks_ = (await session.execute(
            select(PlannerTask).where(PlannerTask.user_id == uid, PlannerTask.done.is_(False),
                                      PlannerTask.due_at > (now or utcnow()), PlannerTask.due_at <= soon)
            .order_by(PlannerTask.due_at).limit(3)
        )).scalars().all()
        out.append((uid, items, list(tasks_)))
    if out:
        await session.commit()
    return out


async def done_by_owner(session: AsyncSession, telegram_user: User, task_id: int) -> PlannerTask | None:
    """The "Done" button under a deadline reminder (bot). None if it is not theirs any more."""
    try:
        return await set_done(session, telegram_user, task_id, True)
    except ServiceError:
        return None


async def stats(session: AsyncSession) -> dict:
    users = await session.scalar(select(func.count(func.distinct(TimetableEntry.user_id))))
    entries = await session.scalar(select(func.count(TimetableEntry.id)))
    open_tasks = await session.scalar(select(func.count(PlannerTask.id)).where(PlannerTask.done.is_(False)))
    done_tasks = await session.scalar(select(func.count(PlannerTask.id)).where(PlannerTask.done.is_(True)))
    return {"timetable_users": int(users or 0), "classes": int(entries or 0),
            "open_tasks": int(open_tasks or 0), "done_tasks": int(done_tasks or 0)}
