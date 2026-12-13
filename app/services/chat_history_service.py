"""v9: chat history on the server (see app.database.models.history).

* Each person sees the last `chat_history_hours` (24 h) of a chat, Premium the last
  `chat_history_hours_premium` (120 h). The window belongs to the reader.
* Photos are re-encoded (EXIF / GPS removed) and stored as files with random names,
  voice messages too; the chat carries only their URLs, so phones keep every photo.
* cleanup() removes what nobody may see any more and everything of ended chats.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import plans
from app.core.config import Settings
from app.database.base import utcnow
from app.database.models import (
    MATCH_ACTIVE,
    MSG_IMAGE,
    MSG_TEXT,
    MSG_VOICE,
    AnonymousMatch,
    ChatMessage,
    User,
)
from app.services import media_service

logger = logging.getLogger(__name__)

PAGE = 300  # messages per history request
MEDIA_URL = "/media/chat/"


def window_hours(settings: Settings, who) -> int | None:
    """Hours of history a reader sees. `who`: the reader (v17: by tier; None = the whole chat,
    VIP) or a bool "has Premium" (older callers)."""
    if isinstance(who, bool):
        return settings.chat_history_hours_premium if who else settings.chat_history_hours
    return plans.history_hours(settings, who)


def since_for(settings: Settings, who, now: datetime | None = None) -> datetime:
    hours = window_hours(settings, who)
    if hours is None:
        return datetime(2000, 1, 1, tzinfo=timezone.utc)
    return (now or utcnow()) - timedelta(hours=hours)


def media_url(name: str | None) -> str | None:
    return MEDIA_URL + name if name else None


def save_image(settings: Settings, raw_b64: str) -> str:
    """Clean JPEG on disk -> file name (raises ServiceError image_failed / image_too_large)."""
    data = media_service.process_image(raw_b64, media_service.CHAT_SIDE)
    return media_service.save_file(settings, "chat", data)


def save_audio(settings: Settings, blob: bytes, mime: str) -> str | None:
    ext = media_service.AUDIO_EXT.get(mime)
    return media_service.save_file(settings, "chat", blob, ext) if ext else None


async def store(
    session: AsyncSession, *, message_id: int, match_id: int, sender_id: int, kind: str, text: str = "",
    media: str | None = None, duration: float | None = None, spoiler: bool = False, reply: dict | None = None,
    at: datetime | None = None,
) -> None:
    session.add(ChatMessage(
        id=message_id, match_id=match_id, sender_id=sender_id, kind=kind, text=text or "", media=media,
        duration=duration, spoiler=spoiler, reply=json.dumps(reply, ensure_ascii=False) if reply else None,
        created_at=at or utcnow(),
    ))
    await session.commit()


async def get(session: AsyncSession, match_id: int, message_id: int) -> ChatMessage | None:
    row = await session.get(ChatMessage, message_id)
    return row if row is not None and row.match_id == match_id else None


async def edit(session: AsyncSession, match_id: int, message_id: int, text: str) -> None:
    row = await get(session, match_id, message_id)
    if row is not None and row.kind == MSG_TEXT:
        row.text = text
        row.edited = True
        await session.commit()


async def remove(session: AsyncSession, settings: Settings, match_id: int, message_id: int) -> None:
    row = await get(session, match_id, message_id)
    if row is None:
        return
    name = row.media
    await session.delete(row)
    await session.commit()
    if name:
        media_service.delete_file(settings, "chat", name)


async def react(session: AsyncSession, match_id: int, message_id: int, user_id: int, emoji: str | None) -> None:
    row = await get(session, match_id, message_id)
    if row is None:
        return
    try:
        current = json.loads(row.reactions or "{}")
    except ValueError:
        current = {}
    if emoji:
        current[str(user_id)] = emoji
    else:
        current.pop(str(user_id), None)
    row.reactions = json.dumps(current, ensure_ascii=False) if current else None
    await session.commit()


HIDE_MAX = 200  # messages per "delete for me" request


def _hidden_ids(row: ChatMessage) -> set[str]:
    return {p for p in (row.hidden_for or "").split(",") if p}


async def hide(session: AsyncSession, settings: Settings, match: AnonymousMatch, user_id: int,
               ids: list | None = None, everything: bool = False) -> int:
    """v10.5 "delete for me": the messages leave this person's view (the partner keeps them).
    Removed from both views -> the row and its file are deleted. -> messages hidden"""
    query = select(ChatMessage).where(ChatMessage.match_id == match.id)
    if not everything:
        wanted = [i for i in (ids or [])[:HIDE_MAX] if isinstance(i, int) and not isinstance(i, bool)]
        if not wanted:
            return 0
        query = query.where(ChatMessage.id.in_(wanted))
    both = {str(match.user_a_id), str(match.user_b_id)}
    me = str(user_id)
    files: list[str] = []
    count = 0
    for row in (await session.execute(query)).scalars().all():
        hidden = _hidden_ids(row)
        if me in hidden:
            continue
        hidden.add(me)
        count += 1
        if both <= hidden:
            if row.media:
                files.append(row.media)
            await session.delete(row)
        else:
            row.hidden_for = "," + ",".join(sorted(hidden)) + ","
    await session.commit()
    for name in files:
        media_service.delete_file(settings, "chat", name)
    return count


def payload(row: ChatMessage, viewer_id: int) -> dict:
    """The message the way the app keeps it (dir in/out from the reader's side)."""
    out = {
        "id": row.id, "ts": int(_aware(row.created_at).timestamp() * 1000), "kind": row.kind,
        "text": row.text or "", "dir": "out" if row.sender_id == viewer_id else "in",
    }
    if row.kind == MSG_IMAGE:
        out["image"] = media_url(row.media)
    elif row.kind == MSG_VOICE:
        out["audio"] = media_url(row.media)
        out["duration"] = row.duration or 0
    if row.spoiler:
        out["spoiler"] = True
    if row.edited:
        out["edited"] = True
    if row.reply:
        try:
            reply = json.loads(row.reply)
            out["reply"] = {"id": reply.get("id"), "text": reply.get("text", ""),
                            "mine": reply.get("sender_id") == viewer_id}
        except (ValueError, AttributeError):
            pass
    if row.reactions:
        try:
            marks = json.loads(row.reactions)
        except ValueError:
            marks = {}
        mine = marks.get(str(viewer_id))
        theirs = next((e for uid, e in marks.items() if uid != str(viewer_id)), None)
        if mine or theirs:
            out["reactions"] = {k: v for k, v in (("you", mine), ("partner", theirs)) if v}
    return out


def _aware(value: datetime) -> datetime:
    from datetime import timezone

    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


async def history(
    session: AsyncSession, settings: Settings, viewer: User, match_id: int, after: int = 0, now: datetime | None = None
) -> list[dict]:
    since = since_for(settings, viewer, now)
    rows = (await session.execute(
        select(ChatMessage)
        .where(ChatMessage.match_id == match_id, ChatMessage.id > after, ChatMessage.created_at >= since,
               or_(ChatMessage.hidden_for.is_(None), ChatMessage.hidden_for.not_like(f"%,{viewer.id},%")))
        .order_by(ChatMessage.id.desc()).limit(PAGE)
    )).scalars().all()
    return [payload(r, viewer.id) for r in reversed(rows)]


async def last_messages(session: AsyncSession, match_ids: list[int], viewer_id: int | None = None) -> dict[int, ChatMessage]:
    """The newest stored message of each chat (chat list previews on a new device)."""
    if not match_ids:
        return {}
    cond = ChatMessage.match_id.in_(match_ids)
    if viewer_id is not None:  # v10.5: not one the reader deleted for themselves
        cond = and_(cond, or_(ChatMessage.hidden_for.is_(None), ChatMessage.hidden_for.not_like(f"%,{viewer_id},%")))
    newest = (
        select(ChatMessage.match_id, func.max(ChatMessage.id).label("mid"))
        .where(cond).group_by(ChatMessage.match_id).subquery()
    )
    rows = (await session.execute(select(ChatMessage).join(newest, ChatMessage.id == newest.c.mid))).scalars()
    return {r.match_id: r for r in rows}


def tier_windows(settings: Settings) -> list[tuple[int, list[str]]]:
    """[(hours, paid tiers that see further back)] for every finite history window."""
    windows = {code: plans.perks(settings, code).history_hours for code in (plans.FREE, *plans.TIERS)}
    out = []
    for hours in sorted({h for h in windows.values() if h is not None}):
        longer = [c for c, h in windows.items() if c != plans.FREE and (h is None or h > hours)]
        out.append((hours, longer))
    return out


def paid_users(tiers: list[str], now: datetime):
    """Ids of people whose paid time is running in one of `tiers` (NULL tier = Premium)."""
    return select(User.id).where(
        User.is_premium.is_(True), or_(User.premium_until.is_(None), User.premium_until > now),
        func.coalesce(User.tier, plans.DEFAULT_TIER).in_(tiers),
    )


async def cleanup(session: AsyncSession, settings: Settings, now: datetime | None = None) -> int:
    """Delete messages nobody may see any more (and their files). -> rows removed."""
    now = now or utcnow()
    ended = select(AnonymousMatch.id).where(AnonymousMatch.status != MATCH_ACTIVE)
    # v17: a message stays while one of the two people may still see it - each tier has its own
    # window and VIP has none (kept while the chat lasts).
    conds = [ChatMessage.match_id.in_(ended)]
    for hours, longer in tier_windows(settings):
        cutoff = now - timedelta(hours=hours)
        if not longer:
            conds.append(ChatMessage.created_at < cutoff)
            continue
        keep = paid_users(longer, now)
        keep_chats = select(AnonymousMatch.id).where(or_(
            AnonymousMatch.user_a_id.in_(keep), AnonymousMatch.user_b_id.in_(keep)))
        conds.append(and_(ChatMessage.created_at < cutoff, ChatMessage.match_id.not_in(keep_chats)))
    rows = (await session.execute(select(ChatMessage.id, ChatMessage.media).where(or_(*conds)).limit(5000))).all()
    if not rows:
        return 0
    await session.execute(delete(ChatMessage).where(ChatMessage.id.in_([r[0] for r in rows])))
    await session.commit()
    for _, name in rows:
        if name:
            media_service.delete_file(settings, "chat", name)
    logger.info("chat history cleanup: %s messages removed", len(rows))
    return len(rows)


async def forget_match(session: AsyncSession, settings: Settings, match_id: int) -> None:
    """A chat ended: its messages and files go at once."""
    rows = (await session.execute(
        select(ChatMessage.id, ChatMessage.media).where(ChatMessage.match_id == match_id)
    )).all()
    if not rows:
        return
    await session.execute(delete(ChatMessage).where(ChatMessage.match_id == match_id))
    await session.commit()
    for _, name in rows:
        if name:
            media_service.delete_file(settings, "chat", name)


async def files_of_user(session: AsyncSession, user_id: int) -> list[str]:
    """Account deletion: files of the person's messages (rows go with the user)."""
    return [n for n in (await session.execute(
        select(ChatMessage.media).where(ChatMessage.sender_id == user_id, ChatMessage.media.is_not(None))
    )).scalars() if n]


_ = (MSG_TEXT,)
