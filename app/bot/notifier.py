"""Bot notifications triggered from the Mini App.

Every user notification respects UserSettings (comments / matches / system)
and carries an "Open app" button. Sending runs in background tasks so API
requests never wait for Telegram. v6: a short preview of a chat message is sent
only to its receiver, and only while their app is closed.
"""

from __future__ import annotations

import asyncio
import html
import logging
from typing import Any

from aiogram import Bot
from aiogram.types import InlineKeyboardMarkup
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.bot.keyboards import inline
from app.bot.utils import safe_send, user_lang
from app.core.config import Settings
from app.database.models import Poll, PollOption, Post, User, UserSettings
from app.database.repositories import user_repo
from app.localization import t

logger = logging.getLogger(__name__)

KIND_COMMENTS = "comments"
KIND_MATCHES = "matches"
KIND_SYSTEM = "system"
STAFF_ROLES = ("moderator", "admin")
FRIEND_STORY_GAP = 3 * 3600  # seconds between two "your friend posted a story" waves per person


async def wants(session: AsyncSession, user_id: int, kind: str) -> bool:
    settings = await session.get(UserSettings, user_id)
    if settings is None:
        return True
    return {
        KIND_COMMENTS: settings.notify_comments,
        KIND_MATCHES: settings.notify_matches,
        KIND_SYSTEM: settings.notify_system,
    }.get(kind, True)


def _short(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def support_staff_text(lang: str, ticket, author: User) -> str:
    """Staff view of a support message (bot). Telegram name/username help staff reply in person."""
    name = " ".join(p for p in (author.tg_first_name, author.tg_last_name) if p)
    who = [f"#{author.id}"]
    if name:
        who.append(html.escape(name))
    if author.username:
        who.append("@" + html.escape(author.username))
    who.append(f"ID <code>{author.telegram_id}</code>")
    return t(
        lang,
        "support_staff_new",
        id=ticket.id,
        kind=t(lang, f"support_kind_{ticket.kind}"),
        source=t(lang, f"support_source_{ticket.source}"),
        who=" · ".join(who),
        text=html.escape(_short(ticket.text, 3000)),
    )


async def staff_telegram_ids(session: AsyncSession, settings: Settings) -> set[int]:
    ids = set(settings.admin_id_set)
    rows = await session.execute(select(User.telegram_id).where(User.role.in_(STAFF_ROLES)))
    ids.update(rows.scalars())
    return ids


class Notifier:
    def __init__(self, bot: Bot | None, session_factory: async_sessionmaker[AsyncSession], settings: Settings) -> None:
        self.bot = bot
        self._sf = session_factory
        self._settings = settings
        self._tasks: set[asyncio.Task] = set()
        self._story_pings: dict[int, float] = {}

    def _spawn(self, coro) -> None:
        if self.bot is None:
            coro.close()
            return
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def drain(self) -> None:
        """Wait for queued notifications (shutdown and tests)."""
        while self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)

    # ------------------------------------------------------------ users

    def user(self, user_id: int, key: str, kind: str = KIND_SYSTEM, force: bool = False, **kwargs: Any) -> None:
        self._spawn(self._send_user(user_id, key, kind, force, kwargs))

    async def _send_user(self, user_id: int, key: str, kind: str, force: bool, kwargs: dict) -> None:
        try:
            async with self._sf() as session:
                user = await user_repo.get_by_id(session, user_id)
                if user is None or user.bot_blocked:
                    return
                if not force and not await wants(session, user_id, kind):
                    return
                lang = user_lang(user)
                go = kwargs.pop("go", None)  # v22: the button opens that part of the app (?go=planner ...)
                task_id = kwargs.pop("task_id", None)  # v22.1: deadline reminder -> "Done" button
                quest_buttons = kwargs.pop("quest_buttons", False)  # v23: quests + "do not remind me"
                ask_id = kwargs.pop("ask_id", None)  # v24.1: a new anonymous question -> answer / block / report
                ask_answer = kwargs.pop("ask_answer", False)  # v24.1: an answer -> "get your own link"
                if task_id:
                    markup = inline.task_reminder(lang, self._settings.webapp_url, task_id)
                elif quest_buttons:
                    markup = inline.quest_reminder(lang, self._settings.webapp_url)
                elif ask_id:
                    markup = inline.ask_new(lang, self._settings.webapp_url, ask_id)
                elif ask_answer:
                    markup = inline.ask_answered(lang)
                else:
                    markup = inline.open_app(lang, inline.app_url(self._settings.webapp_url, go))
                await safe_send(self.bot, session, user, t(lang, key, **kwargs), reply_markup=markup)
        except Exception:
            logger.exception("notification %s to user id=%s failed", key, user_id)

    def friend_story(self, owner_id: int, friend_ids: list[int]) -> None:
        """A friend posted a story: tell friends whose app is closed (once per FRIEND_STORY_GAP per owner)."""
        import time

        now = time.time()
        if now - self._story_pings.get(owner_id, 0) < FRIEND_STORY_GAP:
            return
        self._story_pings[owner_id] = now
        self._spawn(self._send_friend_story(owner_id, friend_ids))

    async def _send_friend_story(self, owner_id: int, friend_ids: list[int]) -> None:
        try:
            async with self._sf() as session:
                from app.services import profile_service

                prof = await profile_service.get_profile(session, owner_id)
                name = html.escape(prof.nickname) if prof is not None and prof.nickname else "🎭"
            for fid in friend_ids[:300]:
                await self._send_user(fid, "notify_friend_story", KIND_SYSTEM, False, {"name": name})
                await asyncio.sleep(0.05)
        except Exception:
            logger.exception("friend story notification failed")

    def staff_text(self, key: str, **kwargs: Any) -> None:
        self._spawn(self._send_staff_text(key, kwargs))

    async def _send_staff_text(self, key: str, kwargs: dict) -> None:
        try:
            async with self._sf() as session:
                await self._send_staff(session, lambda lang: (t(lang, key, **kwargs), None))
        except Exception:
            logger.exception("staff notification %s failed", key)

    async def send_now(self, user_id: int, key: str, kind: str = KIND_SYSTEM, **kwargs: Any) -> None:
        """Send and wait (used by the scheduled jobs that pace themselves)."""
        if self.bot is not None:
            await self._send_user(user_id, key, kind, False, kwargs)

    def banned(self, user_id: int) -> None:
        self._spawn(self._send_banned(user_id))

    async def _send_banned(self, user_id: int) -> None:
        from app.bot.utils import ban_text

        try:
            async with self._sf() as session:
                user = await user_repo.get_by_id(session, user_id)
                if user is not None and user.is_banned_now():
                    lang = user_lang(user)
                    # v7: the ban message carries an "Appeal" button (contact the team).
                    await safe_send(self.bot, session, user, ban_text(user, lang), reply_markup=inline.appeal(lang))
        except Exception:
            logger.exception("ban notification to user id=%s failed", user_id)

    # ------------------------------------------------------------ support (v7)

    def support_new(self, ticket_id: int) -> None:
        """A user wrote to the team: every moderator / admin gets it with Answer / Close buttons."""
        self._spawn(self._send_support_new(ticket_id))

    async def _send_support_new(self, ticket_id: int) -> None:
        from app.database.models import SupportTicket

        try:
            async with self._sf() as session:
                ticket = await session.get(SupportTicket, ticket_id)
                if ticket is None:
                    return
                author = await user_repo.get_by_id(session, ticket.user_id)
                if author is None:
                    return
                await self._send_staff(session, lambda lang: (
                    support_staff_text(lang, ticket, author),
                    inline.support_staff(lang, ticket.id, self._settings.webapp_url),
                ))
        except Exception:
            logger.exception("staff notification for support ticket id=%s failed", ticket_id)

    def support_answer(self, ticket_id: int) -> None:
        """Deliver a staff answer to the author (always sent: they asked for it)."""
        self._spawn(self._send_support_answer(ticket_id))

    async def _send_support_answer(self, ticket_id: int) -> None:
        from app.database.models import SupportTicket

        try:
            async with self._sf() as session:
                ticket = await session.get(SupportTicket, ticket_id)
                if ticket is None or not ticket.answer:
                    return
                user = await user_repo.get_by_id(session, ticket.user_id)
                if user is None or user.bot_blocked:
                    return
                lang = user_lang(user)
                text = t(lang, "notify_support_answer", id=ticket.id,
                         answer=html.escape(ticket.answer), question=html.escape(_short(ticket.text, 300)))
                markup = inline.support_user(lang, self._settings.webapp_url)
                await safe_send(self.bot, session, user, text, reply_markup=markup)
        except Exception:
            logger.exception("support answer for ticket id=%s failed", ticket_id)

    # ------------------------------------------------------------ staff

    def new_post(self, post: Post) -> None:
        self._spawn(self._send_staff_post(post.id))

    def new_poll(self, poll: Poll) -> None:
        self._spawn(self._send_staff_poll(poll.id))

    async def _send_staff(self, session: AsyncSession, build) -> None:
        for telegram_id in await staff_telegram_ids(session, self._settings):
            staff = await user_repo.get_by_telegram_id(session, telegram_id)
            lang = user_lang(staff)
            text, markup = build(lang)
            try:
                await self.bot.send_message(telegram_id, text, reply_markup=markup)
            except Exception as exc:  # admin never started the bot, blocked it, etc.
                logger.warning("could not notify staff %s: %s", telegram_id, exc)

    async def _send_staff_post(self, post_id: int) -> None:
        try:
            async with self._sf() as session:
                post = await session.get(Post, post_id)
                if post is None:
                    return

                def build(lang: str) -> tuple[str, InlineKeyboardMarkup]:
                    kind = t(lang, f"kind_{post.kind}")
                    section = f" / {t(lang, 'sec_' + post.section)}" if post.section else ""
                    text = t(lang, "admin_new_post", id=post.id, kind=kind + section, author=post.author_id or "-",
                             text=html.escape(post.text[:3000]))
                    return text, inline.moderation_actions(lang, "post", post.id)

                await self._send_staff(session, build)
        except Exception:
            logger.exception("staff notification for post id=%s failed", post_id)

    async def _send_staff_poll(self, poll_id: int) -> None:
        try:
            async with self._sf() as session:
                poll = await session.get(Poll, poll_id)
                if poll is None:
                    return
                rows = await session.execute(
                    select(PollOption.text).where(PollOption.poll_id == poll.id).order_by(PollOption.position)
                )
                options = "\n".join(f"• {html.escape(text)}" for text in rows.scalars())

                def build(lang: str) -> tuple[str, InlineKeyboardMarkup]:
                    text = t(lang, "admin_new_poll", id=poll.id, author=poll.author_id or "-",
                             question=html.escape(poll.question), options=options)
                    return text, inline.moderation_actions(lang, "poll", poll.id)

                await self._send_staff(session, build)
        except Exception:
            logger.exception("staff notification for poll id=%s failed", poll_id)
