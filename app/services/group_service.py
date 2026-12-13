"""v8: the bot inside Telegram groups (course / faculty chats).

* Anyone in the group can post an anonymous message: /anon gives a button that
  opens the bot in private, the person writes there and the bot posts the text
  to the group without a name. Staff can still see who wrote it (abuse).
* A message reported by REPORT_HIDE different people is hidden automatically.
* Group admins switch anonymous messages on/off and pick the bot's language.
"""

from __future__ import annotations

import logging
import secrets
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.text import clean_text, contains_link
from app.database.base import utcnow
from app.database.models import BotGroup, GroupAnonMessage, User
from app.services.errors import ServiceError

logger = logging.getLogger(__name__)

ANON_MIN, ANON_MAX = 3, 1000
REPORT_HIDE = 3
GROUP_TYPES = ("group", "supergroup")


def _new_token() -> str:
    return secrets.token_urlsafe(9).replace("-", "x").replace("_", "y")[:12]


async def by_chat(session: AsyncSession, chat_id: int) -> BotGroup | None:
    return await session.scalar(select(BotGroup).where(BotGroup.chat_id == chat_id))


async def by_token(session: AsyncSession, token: str) -> BotGroup | None:
    if not token or len(token) > 16:
        return None
    return await session.scalar(select(BotGroup).where(BotGroup.token == token))


async def ensure(
    session: AsyncSession, chat_id: int, title: str | None, language: str | None = None, added_by: int | None = None
) -> tuple[BotGroup, bool]:
    """The group row (created or re-activated). -> (group, newly_active)."""
    group = await by_chat(session, chat_id)
    title = (title or "")[:128]
    if group is not None:
        changed = False
        newly = not group.active
        if newly:
            group.active = True
            changed = True
        if title and group.title != title:
            group.title = title
            changed = True
        if changed:
            await session.commit()
        return group, newly
    group = BotGroup(chat_id=chat_id, token=_new_token(), title=title, language=language or "uz",
                     anon_enabled=True, active=True, added_by_tg=added_by)
    session.add(group)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        existing = await by_chat(session, chat_id)
        if existing is None:
            raise
        return existing, False
    logger.info("bot added to group id=%s", group.id)
    return group, True


async def deactivate(session: AsyncSession, chat_id: int) -> None:
    group = await by_chat(session, chat_id)
    if group is not None and group.active:
        group.active = False
        await session.commit()
        logger.info("bot left group id=%s", group.id)


async def migrate(session: AsyncSession, old_chat_id: int, new_chat_id: int) -> None:
    """A group became a supergroup (new chat id)."""
    group = await by_chat(session, old_chat_id)
    if group is not None and await by_chat(session, new_chat_id) is None:
        group.chat_id = new_chat_id
        await session.commit()


async def set_option(session: AsyncSession, group: BotGroup, *, anon: bool | None = None, language: str | None = None) -> None:
    if anon is not None:
        group.anon_enabled = anon
    if language in ("uz", "ru", "en"):
        group.language = language
    await session.commit()


async def sent_today(session: AsyncSession, group_id: int, user_id: int) -> int:
    since = utcnow() - timedelta(hours=24)
    return int(await session.scalar(
        select(func.count(GroupAnonMessage.id)).where(
            GroupAnonMessage.group_id == group_id,
            GroupAnonMessage.author_id == user_id,
            GroupAnonMessage.created_at >= since,
        )
    ) or 0)


async def create_anon(session: AsyncSession, settings: Settings, user: User, group: BotGroup, text: object) -> GroupAnonMessage:
    """Check and store an anonymous message (sent to the group by the caller)."""
    if user.is_banned_now():
        raise ServiceError("banned", 403)
    if not group.active:
        raise ServiceError("group_gone", 404)
    if not group.anon_enabled:
        raise ServiceError("anon_off", 403)
    body = clean_text(text, ANON_MAX)
    if len(body) < ANON_MIN:
        raise ServiceError("too_short")
    if len(body) > ANON_MAX:
        raise ServiceError("too_long")
    if contains_link(body):
        raise ServiceError("links_blocked")
    if await sent_today(session, group.id, user.id) >= settings.group_anon_daily_limit:
        raise ServiceError("daily_limit", 429)
    msg = GroupAnonMessage(group_id=group.id, author_id=user.id, text=body)
    session.add(msg)
    group.anon_count = (group.anon_count or 0) + 1
    await session.commit()
    return msg


async def set_message_id(session: AsyncSession, msg: GroupAnonMessage, message_id: int | None) -> None:
    msg.message_id = message_id
    await session.commit()


async def drop(session: AsyncSession, msg: GroupAnonMessage) -> None:
    """Sending failed: the message never reached the group."""
    group = await session.get(BotGroup, msg.group_id)
    if group is not None and group.anon_count:
        group.anon_count -= 1
    await session.delete(msg)
    await session.commit()


REPORT_CREATED, REPORT_DUPLICATE, REPORT_HIDDEN, REPORT_GONE = "created", "duplicate", "hidden", "gone"


async def report(session: AsyncSession, msg_id: int, reporter_tg: int) -> tuple[GroupAnonMessage | None, str]:
    msg = await session.get(GroupAnonMessage, msg_id)
    if msg is None or msg.hidden:
        return msg, REPORT_GONE
    who = {p for p in (msg.reporters or "").split(",") if p}
    if str(reporter_tg) in who:
        return msg, REPORT_DUPLICATE
    who.add(str(reporter_tg))
    msg.reporters = ",".join(sorted(who))[:4000]
    msg.reports = len(who)
    status = REPORT_CREATED
    if msg.reports >= REPORT_HIDE:
        msg.hidden = True
        status = REPORT_HIDDEN
    await session.commit()
    return msg, status


async def overview(session: AsyncSession, limit: int = 30) -> dict:
    """Admin panel: groups the bot is in."""
    total = await session.scalar(select(func.count(BotGroup.id)).where(BotGroup.active.is_(True)))
    messages = await session.scalar(select(func.count(GroupAnonMessage.id)))
    rows = (await session.execute(
        select(BotGroup).order_by(BotGroup.active.desc(), BotGroup.anon_count.desc(), BotGroup.id.desc()).limit(limit)
    )).scalars()
    items = [{
        "id": g.id, "title": g.title, "active": g.active, "anon": g.anon_enabled, "language": g.language,
        "messages": g.anon_count, "created": g.created_at.isoformat(),
    } for g in rows]
    return {"active": int(total or 0), "messages": int(messages or 0), "items": items}
