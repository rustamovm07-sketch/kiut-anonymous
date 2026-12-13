"""v21 KIUT events: listing, registration with capacity, reminders, organiser tools.

- Students may propose an event; it stays "pending" until staff (moderator / admin / organizer)
  publish it. Staff-created events are published at once.
- "Official" is a flag only staff can set. The UI shows it only on events the university runs;
  community events are always labelled as such.
- Registration is atomic per (event, user) (unique constraint) and respects the capacity.
- Attendance export gives organisers chat nicknames and times only - never Telegram data.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.text import clean_text
from app.database.base import utcnow
from app.database.models import (
    EVENT_CANCELLED,
    EVENT_CATEGORIES,
    EVENT_PENDING,
    EVENT_PUBLISHED,
    EVENT_REJECTED,
    CampusEvent,
    EventRegistration,
    User,
)
from app.database.repositories import report_repo
from app.services import profile_service
from app.services.errors import ServiceError

logger = logging.getLogger(__name__)

TITLE_MIN, TITLE_MAX = 4, 120
DESC_MAX = 2000
PAGE = 30
REMIND_BEFORE = timedelta(hours=3)
PROPOSALS_PER_DAY = 2
MAX_AHEAD = timedelta(days=365)


def _parse_time(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone(timedelta(hours=5)))  # Tashkent time when no zone is given
    return dt.astimezone(timezone.utc)


def _fields(data: dict) -> dict:
    title = clean_text(data.get("title") or "", TITLE_MAX)[:TITLE_MAX].strip()
    if len(title) < TITLE_MIN:
        raise ServiceError("event_title_short", 400)
    starts = _parse_time(data.get("starts_at"))
    now = utcnow()
    if starts is None or starts < now - timedelta(hours=1) or starts > now + MAX_AHEAD:
        raise ServiceError("event_bad_time", 400)
    ends = _parse_time(data.get("ends_at"))
    if ends is not None and ends <= starts:
        ends = None
    capacity = data.get("capacity")
    if not isinstance(capacity, int) or isinstance(capacity, bool) or capacity <= 0:
        capacity = None
    else:
        capacity = min(capacity, 100_000)
    category = data.get("category")
    return {
        "title": title,
        "description": clean_text(data.get("description") or "", DESC_MAX)[:DESC_MAX].strip(),
        "category": category if category in EVENT_CATEGORIES else "other",
        "venue": clean_text(data.get("venue") or "", 120)[:120].strip(),
        "organizer": clean_text(data.get("organizer") or "", 80)[:80].strip(),
        "starts_at": starts,
        "ends_at": ends,
        "capacity": capacity,
    }


async def propose(session: AsyncSession, user: User, data: dict) -> CampusEvent:
    """A student suggests an event: it is shown only after a moderator publishes it."""
    since = utcnow() - timedelta(days=1)
    recent = await session.scalar(select(func.count(CampusEvent.id)).where(
        CampusEvent.created_by == user.id, CampusEvent.created_at >= since))
    if int(recent or 0) >= PROPOSALS_PER_DAY:
        raise ServiceError("event_limit", 429)
    event = CampusEvent(**_fields(data), official=False, status=EVENT_PENDING, created_by=user.id)
    session.add(event)
    await session.commit()
    return event


async def create(session: AsyncSession, staff: User, data: dict) -> CampusEvent:
    event = CampusEvent(**_fields(data), official=bool(data.get("official")), status=EVENT_PUBLISHED, created_by=staff.id)
    session.add(event)
    await session.flush()
    report_repo.add_admin_log(session, staff.telegram_id, "event_create", None, f"event={event.id}")
    await session.commit()
    return event


async def edit(session: AsyncSession, staff: User, event_id: int, data: dict) -> CampusEvent:
    event = await get(session, event_id)
    for key, value in _fields(data).items():
        setattr(event, key, value)
    if "official" in data:
        event.official = bool(data.get("official"))
    report_repo.add_admin_log(session, staff.telegram_id, "event_edit", None, f"event={event.id}")
    await session.commit()
    return event


async def set_status(session: AsyncSession, staff: User, event_id: int, status: str) -> CampusEvent:
    if status not in (EVENT_PUBLISHED, EVENT_REJECTED, EVENT_CANCELLED):
        raise ServiceError("invalid", 400)
    event = await get(session, event_id)
    event.status = status
    report_repo.add_admin_log(session, staff.telegram_id, "event_" + status, None, f"event={event.id}")
    await session.commit()
    return event


async def get(session: AsyncSession, event_id: int) -> CampusEvent:
    event = await session.get(CampusEvent, event_id)
    if event is None:
        raise ServiceError("not_found", 404)
    return event


async def _counts(session: AsyncSession, ids: list[int]) -> dict[int, int]:
    if not ids:
        return {}
    rows = await session.execute(select(EventRegistration.event_id, func.count(EventRegistration.id))
                                 .where(EventRegistration.event_id.in_(ids)).group_by(EventRegistration.event_id))
    return {eid: int(n) for eid, n in rows.all()}


async def _mine(session: AsyncSession, user: User, ids: list[int]) -> set[int]:
    if not ids:
        return set()
    rows = await session.execute(select(EventRegistration.event_id).where(
        EventRegistration.user_id == user.id, EventRegistration.event_id.in_(ids)))
    return set(rows.scalars())


def card(event: CampusEvent, going: int, mine: bool) -> dict:
    return {
        "id": event.id, "title": event.title, "description": event.description, "category": event.category,
        "venue": event.venue, "organizer": event.organizer, "official": event.official,
        "starts_at": event.starts_at.isoformat(), "ends_at": event.ends_at.isoformat() if event.ends_at else None,
        "capacity": event.capacity, "going": going, "mine": mine, "status": event.status,
        "full": bool(event.capacity and going >= event.capacity),
    }


async def upcoming(session: AsyncSession, user: User, scope: str = "all", offset: int = 0, limit: int = PAGE) -> dict:
    """Published events that have not ended. scope: all | official | community | mine."""
    offset, limit = max(0, offset), max(1, min(limit, 60))
    now = utcnow()
    # not ended: an end time in the future, or (no end time) started less than 3 hours ago
    conds = [CampusEvent.status == EVENT_PUBLISHED,
             or_(CampusEvent.ends_at >= now, and_(CampusEvent.ends_at.is_(None), CampusEvent.starts_at >= now - timedelta(hours=3)))]
    if scope == "official":
        conds.append(CampusEvent.official.is_(True))
    elif scope == "community":
        conds.append(CampusEvent.official.is_(False))
    elif scope == "mine":
        conds.append(CampusEvent.id.in_(select(EventRegistration.event_id).where(EventRegistration.user_id == user.id)))
    rows = list((await session.execute(select(CampusEvent).where(*conds).order_by(CampusEvent.starts_at)
                                       .offset(offset).limit(limit + 1))).scalars())
    more = len(rows) > limit
    rows = rows[:limit]
    ids = [e.id for e in rows]
    counts, mine = await _counts(session, ids), await _mine(session, user, ids)
    return {"items": [card(e, counts.get(e.id, 0), e.id in mine) for e in rows], "next": offset + limit if more else None}


async def detail(session: AsyncSession, user: User, event_id: int, staff: bool = False) -> dict:
    event = await get(session, event_id)
    if event.status != EVENT_PUBLISHED and not staff and event.created_by != user.id:
        raise ServiceError("not_found", 404)
    counts, mine = await _counts(session, [event.id]), await _mine(session, user, [event.id])
    return card(event, counts.get(event.id, 0), event.id in mine)


async def register(session: AsyncSession, user: User, event_id: int) -> dict:
    event = await get(session, event_id)
    if event.status != EVENT_PUBLISHED:
        raise ServiceError("not_found", 404)
    if (event.ends_at or event.starts_at + timedelta(hours=3)) < utcnow():
        raise ServiceError("event_over", 409)
    if event.id in await _mine(session, user, [event.id]):  # already registered (double tap): fine
        return await detail(session, user, event_id)
    if event.capacity:
        going = (await _counts(session, [event.id])).get(event.id, 0)
        if going >= event.capacity:
            raise ServiceError("event_full", 409)
    reg = EventRegistration(event_id=event.id, user_id=user.id)
    session.add(reg)
    try:
        await session.commit()
    except IntegrityError:  # already registered (double tap): fine
        await session.rollback()
        return await detail(session, user, event_id)
    if event.capacity and (await _counts(session, [event.id])).get(event.id, 0) > event.capacity:
        # two people took the last place at the same moment: the later one steps back
        await session.delete(reg)
        await session.commit()
        raise ServiceError("event_full", 409)
    return await detail(session, user, event_id)


async def cancel(session: AsyncSession, user: User, event_id: int) -> dict:
    reg = await session.scalar(select(EventRegistration).where(
        EventRegistration.event_id == event_id, EventRegistration.user_id == user.id))
    if reg is not None:
        await session.delete(reg)
        await session.commit()
    return await detail(session, user, event_id)


async def staff_list(session: AsyncSession, status: str = "pending", offset: int = 0, limit: int = PAGE) -> dict:
    offset, limit = max(0, offset), max(1, min(limit, 100))
    conds = [CampusEvent.status == status] if status in (EVENT_PENDING, EVENT_PUBLISHED, EVENT_REJECTED, EVENT_CANCELLED) else []
    order = CampusEvent.starts_at.desc() if status != EVENT_PENDING else CampusEvent.created_at
    rows = list((await session.execute(select(CampusEvent).where(*conds).order_by(order).offset(offset).limit(limit))).scalars())
    counts = await _counts(session, [e.id for e in rows])
    total = int(await session.scalar(select(func.count(CampusEvent.id)).where(*conds)) or 0)
    return {"items": [card(e, counts.get(e.id, 0), False) for e in rows], "total": total,
            "next": offset + limit if offset + limit < total else None}


async def count_pending(session: AsyncSession) -> int:
    return int(await session.scalar(select(func.count(CampusEvent.id)).where(CampusEvent.status == EVENT_PENDING)) or 0)


async def attendance(session: AsyncSession, staff: User, event_id: int) -> list[list[str]]:
    """CSV rows for organisers: chat nickname + registration time (no Telegram data)."""
    event = await get(session, event_id)
    rows = (await session.execute(select(EventRegistration).where(EventRegistration.event_id == event.id)
                                  .order_by(EventRegistration.id))).scalars().all()
    profiles = await profile_service.profiles_for(session, [r.user_id for r in rows])
    out = [["#", "nickname", "registered_at"]]
    for i, r in enumerate(rows, 1):
        p = profiles.get(r.user_id)
        out.append([str(i), (p.nickname if p is not None and p.nickname else f"#{r.user_id}"),
                    r.created_at.strftime("%Y-%m-%d %H:%M")])
    report_repo.add_admin_log(session, staff.telegram_id, "event_export", None, f"event={event.id} rows={len(rows)}")
    await session.commit()
    return out


async def due_reminders(session: AsyncSession) -> list[tuple[int, CampusEvent]]:
    """(user_id, event) pairs to remind now; marks them so each person is reminded once."""
    now = utcnow()
    rows = (await session.execute(
        select(EventRegistration, CampusEvent).join(CampusEvent, CampusEvent.id == EventRegistration.event_id)
        .where(EventRegistration.reminded.is_(False), CampusEvent.status == EVENT_PUBLISHED,
               CampusEvent.starts_at > now, CampusEvent.starts_at <= now + REMIND_BEFORE)
        .limit(500)
    )).all()
    if not rows:
        return []
    await session.execute(update(EventRegistration).where(EventRegistration.id.in_([r.id for r, _ in rows]))
                          .values(reminded=True))
    await session.commit()
    return [(reg.user_id, event) for reg, event in rows]
