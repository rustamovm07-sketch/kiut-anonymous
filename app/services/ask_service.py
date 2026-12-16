"""v24.1 anonymous questions: personal links, sending (with anti-spam limits), the inbox,
answers, hiding, blocking a writer and reporting to the moderators.

Limits (a writer): ASK_PER_HOUR questions an hour in total, ASK_PER_OWNER_HOUR to one person;
links / @usernames are not allowed (spam, de-anonymisation); 1..ASK_MAX characters.
"""

from __future__ import annotations

import secrets
from datetime import timedelta

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.text import clean_text, contains_link
from app.database.base import utcnow
from app.database.models import (
    ASK_ANSWERED,
    ASK_HIDDEN,
    ASK_NEW,
    ASK_READ,
    AskBlock,
    AskLink,
    AskMessage,
    User,
)
from app.services.errors import ServiceError

ASK_MAX = 500
ASK_PER_HOUR = 12
ASK_PER_OWNER_HOUR = 5
PAGE = 30
_TOKEN_CHARS = "abcdefghijkmnpqrstuvwxyz23456789"  # no 0/o/1/l: easy to read in a story


def _new_token() -> str:
    return "".join(secrets.choice(_TOKEN_CHARS) for _ in range(8))


def valid_token(token: str | None) -> bool:
    return bool(token) and 4 <= len(token) <= 16 and all(c in _TOKEN_CHARS for c in token)


def bot_link(settings: Settings, token: str) -> str:
    return f"https://t.me/{settings.bot_username}?start=q_{token}" if settings.bot_username else ""


async def link_of(session: AsyncSession, user: User) -> AskLink:
    uid = user.id
    row = await session.get(AskLink, uid)
    if row is not None:
        return row
    dialect = session.get_bind().dialect.name
    for _ in range(5):
        token = _new_token()
        if dialect in ("sqlite", "postgresql"):
            # two requests of one person at once (the app loads the card twice on start) both
            # created the link -> "UNIQUE constraint failed". Insert-if-missing never fails and
            # needs no rollback (a rollback would expire `user` for the caller).
            if dialect == "sqlite":
                from sqlalchemy.dialects.sqlite import insert
            else:
                from sqlalchemy.dialects.postgresql import insert
            await session.execute(
                insert(AskLink).values(user_id=uid, token=token, enabled=True).on_conflict_do_nothing()
            )
            await session.commit()
            row = await session.get(AskLink, uid, populate_existing=True)
            if row is not None:
                return row
            continue  # the token was taken (very rare): try another one
        if await session.scalar(select(AskLink.user_id).where(AskLink.token == token)) is not None:
            continue
        row = AskLink(user_id=uid, token=token, enabled=True)
        session.add(row)
        try:
            await session.commit()
        except IntegrityError:
            await session.rollback()
            row = await session.get(AskLink, uid)
            if row is None:
                raise
        return row
    raise RuntimeError("could not make a free ask link token")


async def by_token(session: AsyncSession, token: str) -> AskLink | None:
    if not valid_token(token):
        return None
    return await session.scalar(select(AskLink).where(AskLink.token == token))


async def owner_name(session: AsyncSession, owner_id: int) -> str:
    from app.services import profile_service

    prof = await profile_service.get_profile(session, owner_id)
    return prof.nickname if prof is not None and prof.nickname else ""


async def count_joined(session: AsyncSession, token: str) -> None:
    """A new person came to the bot through this link (the referral itself is in user_service)."""
    await session.execute(update(AskLink).where(AskLink.token == token).values(joined=AskLink.joined + 1))
    await session.commit()


def card(m: AskMessage) -> dict:
    return {"id": m.id, "text": m.text, "answer": m.answer, "status": m.status,
            "created": m.created_at.isoformat(), "answered": m.answered_at.isoformat() if m.answered_at else None}


async def new_count(session: AsyncSession, owner_id: int) -> int:
    return int(await session.scalar(select(func.count(AskMessage.id)).where(
        AskMessage.owner_id == owner_id, AskMessage.status == ASK_NEW)) or 0)


async def inbox(session: AsyncSession, settings: Settings, user: User, offset: int = 0) -> dict:
    link = await link_of(session, user)
    rows = list((await session.execute(select(AskMessage).where(
        AskMessage.owner_id == user.id, AskMessage.status != ASK_HIDDEN).order_by(AskMessage.id.desc())
        .offset(max(0, offset)).limit(PAGE + 1))).scalars())
    return {
        "link": bot_link(settings, link.token), "token": link.token, "enabled": link.enabled,
        "received": link.received, "joined": link.joined, "new": await new_count(session, user.id),
        "items": [card(m) for m in rows[:PAGE]], "next": offset + PAGE if len(rows) > PAGE else None,
    }


async def mark_read(session: AsyncSession, user: User) -> None:
    await session.execute(update(AskMessage).where(AskMessage.owner_id == user.id, AskMessage.status == ASK_NEW)
                          .values(status=ASK_READ))
    await session.commit()


async def set_enabled(session: AsyncSession, user: User, on: bool) -> bool:
    link = await link_of(session, user)
    link.enabled = bool(on)
    await session.commit()
    return link.enabled


async def send(session: AsyncSession, settings: Settings, sender: User, token: str, text: object) -> tuple[AskMessage, AskLink]:
    link = await by_token(session, token)
    if link is None or not link.enabled:
        raise ServiceError("ask_off", 404)
    if link.user_id == sender.id:
        raise ServiceError("ask_self", 409)
    owner = await session.get(User, link.user_id)
    if owner is None or owner.is_banned_now():
        raise ServiceError("ask_off", 404)
    body = clean_text(text, ASK_MAX).strip()
    if not body:
        raise ServiceError("too_short", 400)
    if len(body) > ASK_MAX:
        raise ServiceError("too_long", 400)
    if contains_link(body):
        raise ServiceError("links_blocked", 400)
    if await session.get(AskBlock, (link.user_id, sender.id)) is not None:
        raise ServiceError("ask_blocked", 403)
    hour_ago = utcnow() - timedelta(hours=1)
    sent = int(await session.scalar(select(func.count(AskMessage.id)).where(
        AskMessage.sender_id == sender.id, AskMessage.created_at >= hour_ago)) or 0)
    to_owner = int(await session.scalar(select(func.count(AskMessage.id)).where(
        AskMessage.sender_id == sender.id, AskMessage.owner_id == link.user_id, AskMessage.created_at >= hour_ago)) or 0)
    if sent >= ASK_PER_HOUR or to_owner >= ASK_PER_OWNER_HOUR:
        raise ServiceError("ask_limit", 429)
    msg = AskMessage(owner_id=link.user_id, sender_id=sender.id, text=body, status=ASK_NEW)
    session.add(msg)
    link.received += 1
    await session.commit()
    return msg, link


async def _own(session: AsyncSession, owner: User, message_id: int) -> AskMessage:
    msg = await session.get(AskMessage, message_id)
    if msg is None or msg.owner_id != owner.id:
        raise ServiceError("not_found", 404)
    return msg


async def answer(session: AsyncSession, owner: User, message_id: int, text: object) -> AskMessage:
    msg = await _own(session, owner, message_id)
    if msg.status == ASK_HIDDEN:
        raise ServiceError("not_found", 404)
    body = clean_text(text, ASK_MAX).strip()
    if not body:
        raise ServiceError("too_short", 400)
    if len(body) > ASK_MAX:
        raise ServiceError("too_long", 400)
    if contains_link(body):
        raise ServiceError("links_blocked", 400)
    if msg.status == ASK_ANSWERED:
        raise ServiceError("ask_answered", 409)
    msg.answer, msg.status, msg.answered_at = body, ASK_ANSWERED, utcnow()
    await session.commit()
    return msg


async def hide(session: AsyncSession, owner: User, message_id: int) -> None:
    msg = await _own(session, owner, message_id)
    msg.status = ASK_HIDDEN
    await session.commit()


async def block(session: AsyncSession, owner: User, message_id: int) -> None:
    """Block whoever wrote this (the owner never learns who); their message is hidden."""
    msg = await _own(session, owner, message_id)
    if msg.sender_id is not None and await session.get(AskBlock, (owner.id, msg.sender_id)) is None:
        session.add(AskBlock(owner_id=owner.id, sender_id=msg.sender_id))
    msg.status = ASK_HIDDEN
    await session.commit()


async def report(session: AsyncSession, owner: User, message_id: int) -> AskMessage:
    """Sent to the moderators (they can see who wrote it and act); hidden for the owner."""
    msg = await _own(session, owner, message_id)
    msg.reported = True
    msg.status = ASK_HIDDEN
    await session.commit()
    return msg


async def stats(session: AsyncSession) -> dict:
    day_ago = utcnow() - timedelta(days=1)
    return {
        "links": int(await session.scalar(select(func.count(AskLink.user_id))) or 0),
        "questions": int(await session.scalar(select(func.count(AskMessage.id))) or 0),
        "questions_24h": int(await session.scalar(select(func.count(AskMessage.id)).where(AskMessage.created_at >= day_ago)) or 0),
        "joined": int(await session.scalar(select(func.coalesce(func.sum(AskLink.joined), 0))) or 0),
        "reported": int(await session.scalar(select(func.count(AskMessage.id)).where(AskMessage.reported.is_(True))) or 0),
    }
