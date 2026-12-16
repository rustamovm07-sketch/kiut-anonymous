"""v6 scheduled bot messages that keep people informed (run from the maintenance loop).

* "What's new" once per release to everyone (APP_VERSION).
* Premium ends soon / ended reminders.
* Evening digest: how many people viewed your profile today.
* Housekeeping: expired stories, idle chats.

Every message respects the user's notification switches and the bot's sending speed.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.release import APP_VERSION, RELEASE_GO  # one place for the version (also shown in the app)
from app.core.text import TASHKENT_TZ, tashkent_date
from app.database.base import utcnow
from app.database.models import AppConfig, ProfileView, User
from app.services import billing_service, media_service

logger = logging.getLogger(__name__)

ANNOUNCED_KEY = "announced_version"
DIGEST_KEY = "digest_day"
DIGEST_HOUR = 19  # Tashkent time


async def _config(session: AsyncSession, key: str) -> str | None:
    row = await session.get(AppConfig, key)
    return row.value if row is not None else None


async def _set_config(session: AsyncSession, key: str, value: str) -> None:
    row = await session.get(AppConfig, key)
    if row is None:
        session.add(AppConfig(key=key, value=value))
    else:
        row.value = value
    await session.commit()


async def announce_release(notifier, sf: async_sessionmaker[AsyncSession], settings: Settings) -> int:
    """Tell every registered user what is new in this release (once per APP_VERSION)."""
    async with sf() as session:
        if await _config(session, ANNOUNCED_KEY) == APP_VERSION:
            return 0
        # Mark first: a crash half-way must never send the news twice.
        await _set_config(session, ANNOUNCED_KEY, APP_VERSION)
        ids = list((await session.execute(
            select(User.id).where(User.terms_accepted_at.is_not(None), User.bot_blocked.is_(False))
        )).scalars())
    gap = 1 / max(1, settings.broadcast_rate_per_second)
    for uid in ids:
        # v24.1: the button opens the release's main new part of the app (release.RELEASE_GO)
        await notifier.send_now(uid, f"notify_whats_new_{APP_VERSION}", go=RELEASE_GO or None,
                                premium_price=settings.premium_stars_price,
                                searches=settings.free_hourly_searches, history_free=settings.chat_history_hours,
                                history_premium_days=round(settings.chat_history_hours_premium / 24))
        await asyncio.sleep(gap)
    logger.info("release %s announced to %s users", APP_VERSION, len(ids))
    return len(ids)


async def premium_reminders(notifier, sf: async_sessionmaker[AsyncSession], settings: Settings) -> int:
    async with sf() as session:
        notices = await billing_service.premium_notices(session)
        items = [(u.id, kind) for u, kind in notices]
    week = billing_service.plan_by_code("1w")
    week_price = billing_service.prices(settings, week)[0].amount if week else settings.premium_stars_price
    for uid, kind in items:
        key = "notify_premium_ending" if kind == "ending" else "notify_premium_ended"
        await notifier.send_now(uid, key, week_price=week_price, price=settings.premium_stars_price)
        await asyncio.sleep(0.05)
    return len(items)


def _digest_due(now: datetime) -> str | None:
    local = now.astimezone(TASHKENT_TZ)
    return local.date().isoformat() if local.hour >= DIGEST_HOUR else None


async def evening_digest(notifier, sf: async_sessionmaker[AsyncSession], settings: Settings) -> int:
    """Once a day after 19:00: "N people viewed your profile today" (who exactly: Premium)."""
    day = _digest_due(utcnow())
    if day is None:
        return 0
    async with sf() as session:
        if await _config(session, DIGEST_KEY) == day:
            return 0
        await _set_config(session, DIGEST_KEY, day)
        rows = (await session.execute(
            select(ProfileView.viewed_id, func.count(ProfileView.id))
            .where(ProfileView.day == tashkent_date(utcnow()))
            .group_by(ProfileView.viewed_id)
        )).all()
        counts = {uid: int(n) for uid, n in rows}
        users = {u.id: u for u in (await session.execute(
            select(User).where(User.id.in_(list(counts)), User.bot_blocked.is_(False))
        )).scalars()} if counts else {}
        targets = [(uid, n, users[uid].has_premium()) for uid, n in counts.items() if uid in users]
    for uid, n, premium in targets:
        await notifier.send_now(uid, "notify_digest_views_premium" if premium else "notify_digest_views", n=n)
        await asyncio.sleep(0.05)
    return len(targets)


async def housekeeping(hub, sf: async_sessionmaker[AsyncSession], settings: Settings) -> None:
    from app.services import inline_poll_service

    async with sf() as session:
        removed = await media_service.cleanup_expired(session, settings)
        drafts = await inline_poll_service.cleanup(session)
    if removed:
        logger.info("removed %s expired stories", removed)
    if drafts:
        logger.info("removed %s unused inline poll drafts", drafts)
    await hub.expire_idle_chats(timedelta(hours=settings.chat_idle_hours))
    # v9: chat history older than the reader's window, and everything of ended chats.
    from app.services import chat_history_service

    from app.services import groupchat_service

    async with sf() as session:
        await chat_history_service.cleanup(session, settings)
        await groupchat_service.cleanup(session, settings)  # v10.5 group messages


# ------------------------------------------------------------------ v8 growth

STREAK_KEY = "streak_reminder_day"


async def _chatting(session: AsyncSession, a: int, b: int) -> bool:
    """The two still have an open chat (otherwise they cannot keep the streak)."""
    from sqlalchemy import and_, or_

    from app.database.models import MATCH_ACTIVE, AnonymousMatch

    found = await session.scalar(
        select(AnonymousMatch.id).where(
            AnonymousMatch.status == MATCH_ACTIVE,
            or_(and_(AnonymousMatch.user_a_id == a, AnonymousMatch.user_b_id == b),
                and_(AnonymousMatch.user_a_id == b, AnonymousMatch.user_b_id == a)),
        ).limit(1)
    )
    return found is not None


async def streak_reminders(notifier, sf: async_sessionmaker[AsyncSession], settings: Settings) -> int:
    """Once a day in the evening: "your 🔥 N-day streak with X ends tonight - write to them"."""
    import html

    from app.services import profile_service, streak_service

    if not settings.chat_streaks:
        return 0
    local = utcnow().astimezone(TASHKENT_TZ)
    if local.hour < settings.streak_reminder_hour:
        return 0
    day = local.date().isoformat()
    targets: list[tuple[int, int, str]] = []
    async with sf() as session:
        if await _config(session, STREAK_KEY) == day:
            return 0
        await _set_config(session, STREAK_KEY, day)
        for uid, partner, n in await streak_service.due_reminders(session):
            if not await _chatting(session, uid, partner):
                continue
            prof = await profile_service.get_profile(session, partner)
            name = prof.nickname if prof is not None and prof.nickname and not prof.incognito else "🎭"
            targets.append((uid, n, html.escape(name)))
    for uid, n, name in targets:
        await notifier.send_now(uid, "notify_streak_risk", kind="matches", n=n, name=name)
        await asyncio.sleep(0.05)
    return len(targets)


async def channel_autopost(bot, sf: async_sessionmaker[AsyncSession], settings: Settings) -> bool:
    """Post the best approved post of the last days to the public channel when it is time."""
    from app.services import channel_service

    if bot is None or not channel_service.enabled(settings):
        return False
    async with sf() as session:
        row = await channel_service.autopost(session, bot, settings)
    return row is not None


async def planner_reminders(notifier, sf: async_sessionmaker[AsyncSession]) -> int:
    """v22: "your class starts in N minutes" and deadline reminders (a day / two hours before).
    Rows are marked before sending, so a crash never repeats a reminder."""
    import html

    from app.services import planner_service

    async with sf() as session:
        classes = await planner_service.due_class_reminders(session)
        tasks = await planner_service.due_task_reminders(session)
        classes = [(uid, e.subject, e.starts, e.room) for uid, e in classes]
        tasks = [(uid, t.id, t.title, t.subject, t.due_at, stage) for uid, t, stage in tasks]
        digests = await planner_service.due_morning_digests(session)
        digests = [(uid, [(e.starts, e.ends, e.subject, e.room) for e in items],
                    [(t.title, t.due_at) for t in todo]) for uid, items, todo in digests]
    for uid, subject, starts, room in classes:
        notifier.user(uid, "notify_class_soon", go="timetable", subject=html.escape(subject), time=starts,
                      room=html.escape(room or "—"))
    for uid, task_id, title, subject, due_at, stage in tasks:
        notifier.user(uid, "notify_task_day" if stage == 1 else "notify_task_soon", task_id=task_id, title=html.escape(title),
                      subject=html.escape(subject or "—"), time=due_at.astimezone(TASHKENT_TZ).strftime("%d.%m %H:%M"))
    for uid, items, todo in digests:
        # v22.1: the morning message - today's classes (+ deadlines within two days)
        lines = "\n".join(f"🔹 <b>{s}–{e}</b> {html.escape(subj)}" + (f" · {html.escape(room)}" if room else "")
                          for s, e, subj, room in items)
        if todo:
            lines += "\n\n" + "\n".join(f"⏰ {due.astimezone(TASHKENT_TZ).strftime('%d.%m %H:%M')} — {html.escape(title)}"
                                        for title, due in todo)
        notifier.user(uid, "notify_morning", go="planner", n=len(items), first=items[0][0], classes=lines)
    return len(classes) + len(tasks) + len(digests)


_QUEST_RUNNING = False


async def quest_reminders(notifier, sf: async_sessionmaker[AsyncSession], settings: Settings) -> int:
    """v23: once a day after the admin's hour - "N bonus quests are waiting (+points / Premium)".

    Only people with quests still to do; each message has a "do not remind me" button; the
    "system" notification switch is respected; paced like the other mass messages."""
    global _QUEST_RUNNING
    from app.services import quest_service

    if _QUEST_RUNNING:  # the previous wave is still being sent
        return 0
    _QUEST_RUNNING = True
    try:
        async with sf() as session:
            due = await quest_service.due_reminders(session)
        gap = 1 / max(1, settings.broadcast_rate_per_second)
        for uid, n, points, days in due:
            variant = ("p" if points else "") + ("d" if days else "") or "g"
            await notifier.send_now(uid, f"notify_quests_{variant}", n=n, points=f"{points:,}".replace(",", " "),
                                    days=days, quest_buttons=True)
            await asyncio.sleep(gap)
        if due:
            logger.info("quest reminders sent to %s users", len(due))
        return len(due)
    finally:
        _QUEST_RUNNING = False


async def event_reminders(notifier, sf: async_sessionmaker[AsyncSession]) -> int:
    """v21: one reminder per registered person, about 3 hours before an event starts
    (respects the "system" notification switch)."""
    import html

    from app.services import events_service

    async with sf() as session:
        due = await events_service.due_reminders(session)
    for user_id, event in due:
        when = (event.starts_at + timedelta(hours=5)).strftime("%H:%M")  # Tashkent time
        notifier.user(user_id, "notify_event_reminder", title=html.escape(event.title),
                      time=when, venue=html.escape(event.venue or "-"))
    return len(due)
