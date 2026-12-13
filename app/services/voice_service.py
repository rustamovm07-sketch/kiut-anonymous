"""v21 Student Voice: suggestions, complaints and issue reports with a tracked status.

Workflow (enforced here, not in the UI):
    new -> under_review -> response_provided -> closed
    under_review -> needs_info -> (student adds information) -> under_review
    new / under_review / needs_info -> rejected (with a reason)
A closed or rejected case can be reopened to under_review by staff.

Privacy:
- ``voice_cases`` has no user column. The author lives in ``voice_case_owners``, which only the
  author's own endpoints and the notification step read. Staff cards (``staff_card``) never touch it.
- Identified cases show only the label the student chose (their chat nickname), never Telegram data.
- Notifications tell the author that the status changed; they never reveal which staff member acted.
- Statistics are aggregates; a faculty with fewer than ``MIN_GROUP`` cases is merged into "other".
"""

from __future__ import annotations

import logging
import secrets
import statistics
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import kiut
from app.core.text import clean_text
from app.database.base import utcnow
from app.database.models import (
    VOICE_ANSWERED,
    VOICE_CATEGORIES,
    VOICE_CLOSED,
    VOICE_KINDS,
    VOICE_NEED_INFO,
    VOICE_NEW,
    VOICE_REJECTED,
    VOICE_REVIEW,
    VOICE_STATUSES,
    User,
    VoiceCase,
    VoiceCaseOwner,
    VoiceUpdate,
)
from app.database.repositories import report_repo
from app.services import profile_service
from app.services.errors import ServiceError

logger = logging.getLogger(__name__)

TITLE_MIN, TITLE_MAX = 5, 120
TEXT_MIN, TEXT_MAX = 20, 3000
RESPONSE_MAX = 3000
DAILY_LIMIT = 3  # new cases per person per 24 h
OPEN_LIMIT = 5  # cases not yet answered / closed
PAGE = 30
MIN_GROUP = 3  # smallest group shown separately in statistics (re-identification guard)

# status -> statuses staff may move it to
TRANSITIONS: dict[str, tuple[str, ...]] = {
    VOICE_NEW: (VOICE_REVIEW, VOICE_REJECTED),
    VOICE_REVIEW: (VOICE_NEED_INFO, VOICE_ANSWERED, VOICE_REJECTED),
    VOICE_NEED_INFO: (VOICE_REVIEW, VOICE_REJECTED),
    VOICE_ANSWERED: (VOICE_CLOSED, VOICE_REVIEW),
    VOICE_CLOSED: (VOICE_REVIEW,),
    VOICE_REJECTED: (VOICE_REVIEW,),
}
OPEN_STATUSES = (VOICE_NEW, VOICE_REVIEW, VOICE_NEED_INFO)


def _new_code() -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O, 1/I
    return "V" + "".join(secrets.choice(alphabet) for _ in range(6))


def clean_faculty(value: str | None) -> str | None:
    return value if value and kiut.is_valid_faculty(value) else None


async def submit(
    session: AsyncSession, user: User, *, kind: str, category: str, title: str, text: str,
    anonymous: bool = True, faculty: str | None = None,
) -> VoiceCase:
    title_c = clean_text(title or "", TITLE_MAX)[:TITLE_MAX].strip()
    text_c = clean_text(text or "", TEXT_MAX)[:TEXT_MAX].strip()
    if len(title_c) < TITLE_MIN:
        raise ServiceError("voice_title_short", 400)
    if len(text_c) < TEXT_MIN:
        raise ServiceError("voice_text_short", 400)
    since = utcnow() - timedelta(days=1)
    mine = select(VoiceCaseOwner.case_id).where(VoiceCaseOwner.user_id == user.id)
    recent = await session.scalar(select(func.count(VoiceCase.id)).where(VoiceCase.id.in_(mine), VoiceCase.created_at >= since))
    if int(recent or 0) >= DAILY_LIMIT:
        raise ServiceError("voice_limit", 429)
    waiting = await session.scalar(select(func.count(VoiceCase.id)).where(VoiceCase.id.in_(mine), VoiceCase.status.in_(OPEN_STATUSES)))
    if int(waiting or 0) >= OPEN_LIMIT:
        raise ServiceError("voice_open_limit", 429)

    label = None
    if not anonymous:
        profile = await profile_service.get_profile(session, user.id)
        label = (profile.nickname if profile is not None and profile.nickname else None) or f"#{user.id}"
    code = _new_code()
    while await session.scalar(select(VoiceCase.id).where(VoiceCase.code == code)) is not None:
        code = _new_code()
    case = VoiceCase(
        code=code,
        kind=kind if kind in VOICE_KINDS else "suggestion",
        category=category if category in VOICE_CATEGORIES else "other",
        faculty=clean_faculty(faculty),
        title=title_c,
        text=text_c,
        anonymous=bool(anonymous),
        author_label=label,
        status=VOICE_NEW,
    )
    session.add(case)
    await session.flush()
    session.add(VoiceCaseOwner(case_id=case.id, user_id=user.id))
    session.add(VoiceUpdate(case_id=case.id, author="student", status=VOICE_NEW))
    await session.commit()
    # The log line carries the case id only (no author, no text).
    logger.info("voice case %s submitted (kind=%s, category=%s, anonymous=%s)", case.code, case.kind, case.category, case.anonymous)
    return case


async def _updates(session: AsyncSession, case_id: int) -> list[VoiceUpdate]:
    rows = await session.execute(select(VoiceUpdate).where(VoiceUpdate.case_id == case_id).order_by(VoiceUpdate.id))
    return list(rows.scalars())


def _timeline(updates: list[VoiceUpdate]) -> list[dict]:
    return [{"author": u.author, "status": u.status, "text": u.text, "at": u.created_at.isoformat()} for u in updates]


def _base_card(case: VoiceCase) -> dict:
    return {
        "id": case.id, "code": case.code, "kind": case.kind, "category": case.category, "faculty": case.faculty,
        "title": case.title, "text": case.text, "anonymous": case.anonymous, "status": case.status,
        "response": case.response,
        "responded": case.responded_at.isoformat() if case.responded_at else None,
        "created": case.created_at.isoformat(), "updated": case.updated_at.isoformat(),
    }


async def own_card(session: AsyncSession, case: VoiceCase) -> dict:
    card = _base_card(case)
    card["timeline"] = _timeline(await _updates(session, case.id))
    return card


async def staff_card(session: AsyncSession, case: VoiceCase, with_timeline: bool = False) -> dict:
    """What staff (including the university role) see: never the author's account."""
    card = _base_card(case)
    card["author"] = None if case.anonymous else case.author_label
    card["next"] = list(TRANSITIONS.get(case.status, ()))
    if with_timeline:
        card["timeline"] = _timeline(await _updates(session, case.id))
    return card


async def my_cases(session: AsyncSession, user: User, limit: int = 30) -> list[VoiceCase]:
    rows = await session.execute(
        select(VoiceCase).join(VoiceCaseOwner, VoiceCaseOwner.case_id == VoiceCase.id)
        .where(VoiceCaseOwner.user_id == user.id).order_by(VoiceCase.id.desc()).limit(limit)
    )
    return list(rows.scalars())


async def get_own(session: AsyncSession, user: User, case_id: int) -> VoiceCase:
    owner = await session.get(VoiceCaseOwner, case_id)
    case = await session.get(VoiceCase, case_id)
    if case is None or owner is None or owner.user_id != user.id:
        raise ServiceError("not_found", 404)
    return case


async def add_info(session: AsyncSession, user: User, case_id: int, text: str) -> VoiceCase:
    """The student answers a "needs information" request; the case goes back to review."""
    case = await get_own(session, user, case_id)
    if case.status != VOICE_NEED_INFO:
        raise ServiceError("voice_not_waiting", 409)
    body = clean_text(text or "", TEXT_MAX)[:TEXT_MAX].strip()
    if len(body) < 2:
        raise ServiceError("voice_text_short", 400)
    case.status = VOICE_REVIEW
    session.add(VoiceUpdate(case_id=case.id, author="student", status=VOICE_REVIEW, text=body))
    await session.commit()
    return case


async def get_case(session: AsyncSession, case_id: int) -> VoiceCase:
    case = await session.get(VoiceCase, case_id)
    if case is None:
        raise ServiceError("not_found", 404)
    return case


async def list_cases(session: AsyncSession, status: str = "open", category: str = "", offset: int = 0,
                     limit: int = PAGE) -> dict:
    offset, limit = max(0, offset), max(1, min(limit, 100))
    conds = []
    if status == "open":
        conds.append(VoiceCase.status.in_(OPEN_STATUSES))
    elif status in VOICE_STATUSES:
        conds.append(VoiceCase.status == status)
    if category in VOICE_CATEGORIES:
        conds.append(VoiceCase.category == category)
    total = int(await session.scalar(select(func.count(VoiceCase.id)).where(*conds)) or 0)
    rows = await session.execute(select(VoiceCase).where(*conds).order_by(VoiceCase.id.desc()).offset(offset).limit(limit))
    return {"items": list(rows.scalars()), "total": total, "next": offset + limit if offset + limit < total else None}


async def count_open(session: AsyncSession) -> int:
    return int(await session.scalar(select(func.count(VoiceCase.id)).where(VoiceCase.status == VOICE_NEW)) or 0)


async def owner_of(session: AsyncSession, case_id: int) -> int | None:
    """Only for the status notification (the bot needs to know whom to tell)."""
    owner = await session.get(VoiceCaseOwner, case_id)
    return owner.user_id if owner is not None else None


async def change_status(session: AsyncSession, staff: User, case_id: int, status: str, text: str = "") -> VoiceCase:
    case = await get_case(session, case_id)
    if status not in TRANSITIONS.get(case.status, ()):
        raise ServiceError("voice_bad_status", 409)
    body = clean_text(text or "", RESPONSE_MAX)[:RESPONSE_MAX].strip()
    if status in (VOICE_ANSWERED, VOICE_NEED_INFO, VOICE_REJECTED) and len(body) < 2:
        raise ServiceError("voice_need_text", 400)  # an answer / a question / a reason is required
    now = utcnow()
    case.status = status
    if status == VOICE_ANSWERED:
        case.response, case.responded_at = body, now
    if status in (VOICE_CLOSED, VOICE_REJECTED):
        case.closed_at = now
    elif status == VOICE_REVIEW:
        case.closed_at = None
    session.add(VoiceUpdate(case_id=case.id, author="staff", status=status, text=body or None))
    report_repo.add_admin_log(session, staff.telegram_id, "voice_status", None, f"case={case.code} {status}")
    await session.commit()
    return case


async def log_view(session: AsyncSession, staff: User, case: VoiceCase) -> None:
    """Every staff opening of a case is written to the admin log (privileged access)."""
    report_repo.add_admin_log(session, staff.telegram_id, "voice_view", None, f"case={case.code}")
    await session.commit()


async def stats(session: AsyncSession, days: int = 90) -> dict:
    """Aggregates for the dashboard / university viewer. No texts, no authors."""
    days = max(7, min(days, 365))
    since = utcnow() - timedelta(days=days)
    rows = (await session.execute(
        select(VoiceCase.status, VoiceCase.category, VoiceCase.faculty, VoiceCase.kind,
               VoiceCase.created_at, VoiceCase.responded_at).where(VoiceCase.created_at >= since)
    )).all()
    by_status = {s: 0 for s in VOICE_STATUSES}
    by_category: dict[str, int] = {}
    by_faculty: dict[str, int] = {}
    by_kind = {k: 0 for k in VOICE_KINDS}
    hours = []
    for status, category, faculty, kind, created, responded in rows:
        by_status[status] = by_status.get(status, 0) + 1
        by_category[category] = by_category.get(category, 0) + 1
        by_faculty[faculty or "other"] = by_faculty.get(faculty or "other", 0) + 1
        by_kind[kind] = by_kind.get(kind, 0) + 1
        if responded is not None:
            hours.append((responded - created).total_seconds() / 3600)
    merged: dict[str, int] = {}
    for fac, n in by_faculty.items():
        key = fac if n >= MIN_GROUP else "other"
        merged[key] = merged.get(key, 0) + n
    return {
        "days": days,
        "total": len(rows),
        "by_status": by_status,
        "by_category": dict(sorted(by_category.items(), key=lambda x: -x[1])),
        "by_faculty": dict(sorted(merged.items(), key=lambda x: -x[1])),
        "by_kind": by_kind,
        "answered": len(hours),
        "median_response_hours": round(statistics.median(hours), 1) if hours else None,
        "min_group": MIN_GROUP,
    }


async def export_rows(session: AsyncSession, days: int = 90) -> list[list[str]]:
    """Anonymised CSV rows for authorised staff: no author, no free text from the student."""
    since = utcnow() - timedelta(days=max(7, min(days, 365)))
    rows = await session.execute(select(VoiceCase).where(VoiceCase.created_at >= since).order_by(VoiceCase.id))
    out = [["code", "kind", "category", "faculty", "status", "created", "responded", "response_hours"]]
    for c in rows.scalars():
        hrs = round((c.responded_at - c.created_at).total_seconds() / 3600, 1) if c.responded_at else ""
        out.append([c.code, c.kind, c.category, c.faculty or "", c.status, c.created_at.date().isoformat(),
                    c.responded_at.date().isoformat() if c.responded_at else "", str(hrs)])
    return out
