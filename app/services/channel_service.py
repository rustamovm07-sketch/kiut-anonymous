"""v8 public channel: the best approved posts are re-posted automatically.

* Only approved confessions, questions and community posts (never the "teachers"
  section) with at least CHANNEL_MIN_SCORE (likes + 2 x comments), from the last 3 days.
* One post every CHANNEL_POST_INTERVAL_HOURS between CHANNEL_START_HOUR and
  CHANNEL_END_HOUR (Tashkent). Staff can post one right away or skip it.
* The author is never shown - like in the app. Every post has a "write yours" button.
"""

from __future__ import annotations

import html
import logging
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.text import TASHKENT_TZ
from app.database.base import utcnow
from app.database.models import (
    CHANNEL_POSTED,
    CHANNEL_SKIPPED,
    KIND_COMMUNITY,
    KIND_CONFESSION,
    KIND_QUESTION,
    STATUS_APPROVED,
    ChannelPost,
    Post,
)
from app.localization import t
from app.services.errors import ServiceError

logger = logging.getLogger(__name__)

WINDOW = timedelta(days=3)
KINDS = (KIND_CONFESSION, KIND_QUESTION, KIND_COMMUNITY)
SKIP_SECTIONS = ("teachers",)  # named people: too risky to repost outside the app
TEXT_LIMIT = 1500


def enabled(settings: Settings) -> bool:
    return bool(settings.channel_id.strip())


def chat_ref(settings: Settings) -> int | str:
    raw = settings.channel_id.strip()
    if raw.lstrip("-").isdigit():
        return int(raw)
    return raw if raw.startswith("@") else "@" + raw


def score(post: Post) -> int:
    return (post.likes_count or 0) + (post.comments_count or 0) * 2


async def candidates(session: AsyncSession, settings: Settings, limit: int = 10, now: datetime | None = None) -> list[Post]:
    now = now or utcnow()
    done = select(ChannelPost.post_id)
    stmt = (
        select(Post)
        .where(
            Post.status == STATUS_APPROVED,
            Post.kind.in_(KINDS),
            Post.published_at >= now - WINDOW,
            (Post.likes_count + Post.comments_count * 2) >= settings.channel_min_score,
            Post.id.not_in(done),
        )
        .order_by((Post.likes_count + Post.comments_count * 2).desc(), Post.published_at.desc())
        .limit(limit * 2)
    )
    posts = [p for p in (await session.execute(stmt)).scalars() if p.section not in SKIP_SECTIONS]
    return posts[:limit]


async def last_posted_at(session: AsyncSession) -> datetime | None:
    return await session.scalar(select(func.max(ChannelPost.created_at)).where(ChannelPost.status == CHANNEL_POSTED))


def in_hours(settings: Settings, now: datetime) -> bool:
    hour = now.astimezone(TASHKENT_TZ).hour
    start, end = settings.channel_start_hour, settings.channel_end_hour
    return start <= hour <= end if start <= end else (hour >= start or hour <= end)


def due(settings: Settings, now: datetime, last: datetime | None) -> bool:
    if not enabled(settings) or not in_hours(settings, now):
        return False
    return last is None or now - last >= timedelta(hours=settings.channel_post_interval_hours)


def render(post: Post, lang: str) -> str:
    tag = {KIND_CONFESSION: "channel_tag_confession", KIND_QUESTION: "channel_tag_question"}.get(post.kind, "channel_tag_community")
    body = post.text if len(post.text) <= TEXT_LIMIT else post.text[: TEXT_LIMIT - 1] + "…"
    section = ""
    if post.kind == KIND_COMMUNITY and post.section:
        section = " · " + t(lang, "sec_" + post.section)
    return t(lang, "channel_post", tag=t(lang, tag) + section, text=html.escape(body),
             likes=post.likes_count or 0, comments=post.comments_count or 0)


def keyboard(lang: str, bot_username: str):
    from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text=t(lang, "btn_channel_write"), url=f"https://t.me/{bot_username}?start=ch"),
    ]])


async def publish(session: AsyncSession, bot, settings: Settings, post: Post, by_staff: int | None = None) -> ChannelPost:
    """Send one post to the channel and remember it (never twice)."""
    if not enabled(settings):
        raise ServiceError("channel_off", 409)
    if await session.scalar(select(ChannelPost.id).where(ChannelPost.post_id == post.id)) is not None:
        raise ServiceError("channel_done", 409)
    if post.status != STATUS_APPROVED:
        raise ServiceError("not_found", 404)
    lang = settings.channel_language
    from aiogram.types import LinkPreviewOptions

    try:
        sent = await bot.send_message(chat_ref(settings), render(post, lang),
                                      reply_markup=keyboard(lang, settings.bot_username),
                                      link_preview_options=LinkPreviewOptions(is_disabled=True))
    except Exception as exc:
        logger.warning("channel post failed: %s", exc)
        raise ServiceError("channel_failed", 502)
    row = ChannelPost(post_id=post.id, status=CHANNEL_POSTED, message_id=getattr(sent, "message_id", None), by_staff=by_staff)
    session.add(row)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise ServiceError("channel_done", 409)
    logger.info("post id=%s posted to the channel", post.id)
    return row


async def skip(session: AsyncSession, post_id: int, by_staff: int | None = None) -> None:
    if await session.scalar(select(ChannelPost.id).where(ChannelPost.post_id == post_id)) is not None:
        return
    if await session.get(Post, post_id) is None:
        raise ServiceError("not_found", 404)
    session.add(ChannelPost(post_id=post_id, status=CHANNEL_SKIPPED, by_staff=by_staff))
    await session.commit()


async def autopost(session: AsyncSession, bot, settings: Settings, now: datetime | None = None) -> ChannelPost | None:
    """Called from the maintenance loop: post the best candidate when it is time."""
    now = now or utcnow()
    if not due(settings, now, await last_posted_at(session)):
        return None
    for post in await candidates(session, settings, limit=1, now=now):
        try:
            return await publish(session, bot, settings, post)
        except ServiceError as exc:
            if exc.code == "channel_failed":
                return None
    return None


def brief(post: Post) -> dict:
    return {
        "id": post.id, "kind": post.kind, "section": post.section, "text": post.text[:280],
        "likes": post.likes_count or 0, "comments": post.comments_count or 0, "score": score(post),
        "published": post.published_at.isoformat() if post.published_at else None,
    }


async def overview(session: AsyncSession, settings: Settings) -> dict:
    last = await last_posted_at(session)
    recent_rows = (await session.execute(
        select(ChannelPost, Post).join(Post, Post.id == ChannelPost.post_id)
        .order_by(ChannelPost.created_at.desc()).limit(10)
    )).all()
    posted = await session.scalar(select(func.count(ChannelPost.id)).where(ChannelPost.status == CHANNEL_POSTED))
    nxt = None
    if enabled(settings):
        nxt = (last + timedelta(hours=settings.channel_post_interval_hours)).isoformat() if last else None
    return {
        "enabled": enabled(settings),
        "channel": settings.channel_id.strip() or None,
        "interval_hours": settings.channel_post_interval_hours,
        "hours": [settings.channel_start_hour, settings.channel_end_hour],
        "min_score": settings.channel_min_score,
        "last_posted": last.isoformat() if last else None,
        "next_after": nxt,
        "posted": int(posted or 0),
        "candidates": [brief(p) for p in await candidates(session, settings, limit=8)],
        "recent": [{**brief(p), "status": cp.status, "at": cp.created_at.isoformat()} for cp, p in recent_rows],
    }
