"""v8 chat streaks 🔥: two people who both write to each other every day.

* A day counts when *both* sent at least one message that (Tashkent) day.
* The streak grows by one for every day in a row; a missed day starts it again.
* Reaching some lengths gives both people points (STREAK_REWARDS).
* In the evening the bot reminds people whose streak would end tonight.

Only the pair and the dates are stored - never message contents.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy import and_, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.text import tashkent_date
from app.database.base import utcnow
from app.database.models import ChatStreak, User

logger = logging.getLogger(__name__)

STREAK_REWARDS = {7: 20, 30: 100, 100: 300}  # streak length -> points for each of the two
CELEBRATE = (3, 7, 14, 30, 50, 100, 200, 365)  # lengths the app celebrates
MIN_REMIND = 2  # remind only streaks of at least this many days


def pair_key(a: int, b: int) -> tuple[int, int]:
    return (a, b) if a < b else (b, a)


def view(row: ChatStreak | None, today: date) -> dict:
    """What the app shows: current length, best, "done today" and "ends tonight"."""
    if row is None or row.last_day is None:
        return {"n": 0, "best": row.best if row else 0, "today": False, "risk": False}
    alive = row.last_day >= today - timedelta(days=1)
    n = row.streak if alive else 0
    done = row.last_day == today
    return {"n": n, "best": row.best, "today": done, "risk": bool(n and not done)}


@dataclass(slots=True)
class StreakChange:
    low: int
    high: int
    view: dict
    grew: bool  # the day just became complete (streak +1 or a new streak)
    reward: int  # points each of the two got (0 = none)


async def _load(session: AsyncSession, low: int, high: int) -> ChatStreak | None:
    return await session.scalar(
        select(ChatStreak).where(ChatStreak.user_low_id == low, ChatStreak.user_high_id == high)
    )


async def record_message(
    session: AsyncSession, sender_id: int, partner_id: int, now: datetime | None = None
) -> StreakChange | None:
    """`sender_id` wrote to `partner_id`. -> the change, or None when nothing changed."""
    if sender_id == partner_id:
        return None
    today = tashkent_date(now or utcnow())
    low, high = pair_key(sender_id, partner_id)
    for attempt in range(2):
        row = await _load(session, low, high)
        if row is None:
            row = ChatStreak(user_low_id=low, user_high_id=high, streak=0, best=0,
                             low_wrote=False, high_wrote=False)
            session.add(row)
        if row.day != today:
            row.day = today
            row.low_wrote = False
            row.high_wrote = False
        flag = "low_wrote" if sender_id == low else "high_wrote"
        if getattr(row, flag):
            if row.id is None:
                session.expunge(row)
            return None
        setattr(row, flag, True)
        grew = False
        reward = 0
        if row.low_wrote and row.high_wrote and row.last_day != today:
            row.streak = (row.streak or 0) + 1 if row.last_day == today - timedelta(days=1) else 1
            row.last_day = today
            row.best = max(row.best or 0, row.streak)
            grew = True
            reward = STREAK_REWARDS.get(row.streak, 0)
            if reward:
                for uid in (low, high):
                    person = await session.get(User, uid)
                    if person is not None:
                        person.points += reward
        try:
            await session.commit()
        except IntegrityError:  # both wrote their first message at the same moment
            await session.rollback()
            if attempt == 0:
                continue
            return None
        if grew:
            logger.info("streak pair=%s-%s now %s", low, high, row.streak)
        return StreakChange(low, high, view(row, today), grew, reward)
    return None


async def views_for(session: AsyncSession, user_id: int, partner_ids: list[int], now: datetime | None = None) -> dict[int, dict]:
    """partner_id -> streak view, for the chats of one person."""
    if not partner_ids:
        return {}
    today = tashkent_date(now or utcnow())
    low_side = [p for p in partner_ids if p > user_id]
    high_side = [p for p in partner_ids if p < user_id]
    conds = []
    if low_side:
        conds.append(and_(ChatStreak.user_low_id == user_id, ChatStreak.user_high_id.in_(low_side)))
    if high_side:
        conds.append(and_(ChatStreak.user_high_id == user_id, ChatStreak.user_low_id.in_(high_side)))
    rows = (await session.execute(select(ChatStreak).where(or_(*conds)))).scalars()
    out = {}
    for row in rows:
        partner = row.user_high_id if row.user_low_id == user_id else row.user_low_id
        out[partner] = view(row, today)
    return out


async def view_for_pair(session: AsyncSession, a: int, b: int, now: datetime | None = None) -> dict:
    low, high = pair_key(a, b)
    return view(await _load(session, low, high), tashkent_date(now or utcnow()))


async def due_reminders(session: AsyncSession, now: datetime | None = None) -> list[tuple[int, int, int]]:
    """Streaks that end tonight unless someone writes: [(user to remind, partner, streak)].

    Each pair is reminded at most once a day (reminded_day)."""
    today = tashkent_date(now or utcnow())
    yesterday = today - timedelta(days=1)
    rows = list((await session.execute(
        select(ChatStreak).where(
            ChatStreak.last_day == yesterday,
            ChatStreak.streak >= MIN_REMIND,
            or_(ChatStreak.reminded_day.is_(None), ChatStreak.reminded_day != today),
        ).limit(2000)
    )).scalars())
    out: list[tuple[int, int, int]] = []
    for row in rows:
        wrote_low = row.day == today and row.low_wrote
        wrote_high = row.day == today and row.high_wrote
        if not wrote_low:
            out.append((row.user_low_id, row.user_high_id, row.streak))
        if not wrote_high:
            out.append((row.user_high_id, row.user_low_id, row.streak))
        row.reminded_day = today
    if rows:
        await session.commit()
    return out


def celebrate(n: int) -> bool:
    return n in CELEBRATE
