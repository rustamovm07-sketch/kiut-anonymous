"""v7: "Contact the team" - complaints, suggestions, questions, bug reports and ban appeals.

A user writes from the Mini App or from the bot; staff (moderators and admins) see every
message in the admin panel and in the bot, answer it, and the bot delivers the answer.
The staff member who answered is never shown to the user.
"""

from __future__ import annotations

import logging
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.text import clean_text
from app.database.base import utcnow
from app.database.models import (
    TICKET_ANSWERED,
    TICKET_CLOSED,
    TICKET_KINDS,
    TICKET_OPEN,
    TICKET_STATUSES,
    SupportTicket,
    User,
    UserProfile,
)
from app.database.repositories import report_repo
from app.services.errors import ServiceError

logger = logging.getLogger(__name__)

TEXT_MIN, TEXT_MAX = 5, 2000
ANSWER_MAX = 2000
DAILY_LIMIT = 6  # messages per user per 24 hours (stops spam, enough for real problems)
OPEN_LIMIT = 4  # unanswered messages at once
PAGE = 30


def clean_kind(kind: str | None) -> str:
    return kind if kind in TICKET_KINDS else "other"


async def create_ticket(session: AsyncSession, user: User, kind: str | None, text: str, source: str = "app") -> SupportTicket:
    body = clean_text(text or "", TEXT_MAX)[:TEXT_MAX]
    if len(body) < TEXT_MIN:
        raise ServiceError("support_too_short", 400)
    since = utcnow() - timedelta(days=1)
    recent = await session.scalar(
        select(func.count(SupportTicket.id)).where(SupportTicket.user_id == user.id, SupportTicket.created_at >= since)
    )
    if int(recent or 0) >= DAILY_LIMIT:
        raise ServiceError("support_limit", 429)
    waiting = await session.scalar(
        select(func.count(SupportTicket.id)).where(SupportTicket.user_id == user.id, SupportTicket.status == TICKET_OPEN)
    )
    if int(waiting or 0) >= OPEN_LIMIT:
        raise ServiceError("support_open_limit", 429)
    ticket = SupportTicket(
        user_id=user.id,
        kind=clean_kind(kind),
        text=body,
        source="bot" if source == "bot" else "app",
        status=TICKET_OPEN,
    )
    session.add(ticket)
    await session.commit()
    logger.info("support ticket id=%s from user id=%s kind=%s", ticket.id, user.id, ticket.kind)
    return ticket


async def my_tickets(session: AsyncSession, user: User, limit: int = 20) -> list[SupportTicket]:
    rows = await session.execute(
        select(SupportTicket).where(SupportTicket.user_id == user.id).order_by(SupportTicket.id.desc()).limit(limit)
    )
    return list(rows.scalars())


def own_card(ticket: SupportTicket) -> dict:
    """What the author sees (no staff identity)."""
    return {
        "id": ticket.id,
        "kind": ticket.kind,
        "text": ticket.text,
        "status": ticket.status,
        "answer": ticket.answer,
        "answered": ticket.answered_at.isoformat() if ticket.answered_at else None,
        "created": ticket.created_at.isoformat(),
    }


async def count_open(session: AsyncSession) -> int:
    return int(await session.scalar(select(func.count(SupportTicket.id)).where(SupportTicket.status == TICKET_OPEN)) or 0)


async def list_tickets(session: AsyncSession, status: str = "open", offset: int = 0, limit: int = PAGE) -> dict:
    """Staff inbox: newest first; ``status`` is open | answered | closed | all."""
    offset, limit = max(0, offset), max(1, min(limit, 100))
    stmt = (
        select(SupportTicket, User, UserProfile)
        .join(User, User.id == SupportTicket.user_id)
        .outerjoin(UserProfile, UserProfile.user_id == User.id)
    )
    count = select(func.count(SupportTicket.id))
    if status in TICKET_STATUSES:
        stmt = stmt.where(SupportTicket.status == status)
        count = count.where(SupportTicket.status == status)
    total = int(await session.scalar(count) or 0)
    rows = await session.execute(stmt.order_by(SupportTicket.id.desc()).offset(offset).limit(limit))
    return {"rows": list(rows.all()), "total": total, "next": offset + limit if offset + limit < total else None}


async def get_ticket(session: AsyncSession, ticket_id: int) -> SupportTicket:
    ticket = await session.get(SupportTicket, ticket_id)
    if ticket is None:
        raise ServiceError("not_found", 404)
    return ticket


async def answer_ticket(session: AsyncSession, staff_telegram_id: int, ticket_id: int, text: str) -> SupportTicket:
    ticket = await get_ticket(session, ticket_id)
    body = clean_text(text or "", ANSWER_MAX)[:ANSWER_MAX]
    if len(body) < 1:
        raise ServiceError("support_too_short", 400)
    ticket.answer = body
    ticket.answered_by = staff_telegram_id
    ticket.answered_at = utcnow()
    ticket.status = TICKET_ANSWERED
    report_repo.add_admin_log(session, staff_telegram_id, "support_answer", ticket.user_id, f"ticket={ticket.id}")
    await session.commit()
    return ticket


async def close_ticket(session: AsyncSession, staff_telegram_id: int, ticket_id: int) -> SupportTicket:
    ticket = await get_ticket(session, ticket_id)
    if ticket.status != TICKET_CLOSED:
        ticket.status = TICKET_CLOSED
        report_repo.add_admin_log(session, staff_telegram_id, "support_close", ticket.user_id, f"ticket={ticket.id}")
        await session.commit()
    return ticket


async def reopen_ticket(session: AsyncSession, staff_telegram_id: int, ticket_id: int) -> SupportTicket:
    ticket = await get_ticket(session, ticket_id)
    if ticket.status == TICKET_CLOSED:
        ticket.status = TICKET_ANSWERED if ticket.answer else TICKET_OPEN
        report_repo.add_admin_log(session, staff_telegram_id, "support_reopen", ticket.user_id, f"ticket={ticket.id}")
        await session.commit()
    return ticket
