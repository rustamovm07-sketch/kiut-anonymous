"""Daily rewards, streaks, referral bonuses and spending points.

Anti-fraud for referrals:
* the bonus is not paid at registration; the invited user must accept the
  rules and come back on a later (Tashkent) day ("qualified");
* banned / unreachable invited users never qualify;
* a referrer gets at most REFERRAL_DAILY_CAP bonuses per day;
* a user can be referred only once (unique referred_id) and never by themselves.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.text import tashkent_date, tashkent_day_start
from app.database.base import utcnow
from app.database.models import (
    REFERRAL_PENDING,
    REFERRAL_QUALIFIED,
    SOURCE_POINTS,
    DailyReward,
    Referral,
    User,
)
from app.database.repositories import user_repo
from app.services import billing_service

logger = logging.getLogger(__name__)

BASE_DAILY_POINTS = 10
STREAK_STEP = 5
STREAK_MAX_BONUS_DAYS = 6  # day 7+ gives the maximum


def daily_points(streak: int, premium) -> int:
    """`premium`: True/False (x2 / x1) or, v17, the tier multiplier (Premium+ and VIP x3, VIP+ x4)."""
    points = BASE_DAILY_POINTS + min(max(streak, 1) - 1, STREAK_MAX_BONUS_DAYS) * STREAK_STEP
    if isinstance(premium, bool):
        return points * 2 if premium else points
    return points * max(1, int(premium))


def _multiplier(user: User, now) -> int:
    from app.core import plans
    from app.core.config import get_settings

    return plans.of(get_settings(), user).daily_x if user.has_premium(now) else 1


def _next_streak(user: User, today: date) -> int:
    if user.last_reward_date == today - timedelta(days=1):
        return user.streak + 1
    return 1


@dataclass(slots=True)
class DailyResult:
    claimed: bool
    points: int = 0
    streak: int = 0


async def claim_daily(session: AsyncSession, user: User, now: datetime | None = None) -> DailyResult:
    now = now or utcnow()
    today = tashkent_date(now)
    if user.last_reward_date == today:
        return DailyResult(False, 0, user.streak)
    streak = _next_streak(user, today)
    points = daily_points(streak, _multiplier(user, now))
    session.add(DailyReward(user_id=user.id, reward_date=today, streak=streak, points=points))
    user.streak = streak
    user.points += points
    user.last_reward_date = today
    try:
        await session.commit()
    except IntegrityError:  # double tap from two devices
        await session.rollback()
        await session.refresh(user)
        return DailyResult(False, 0, user.streak)
    return DailyResult(True, points, streak)


def reward_status(user: User, now: datetime | None = None) -> dict:
    now = now or utcnow()
    today = tashkent_date(now)
    claimed = user.last_reward_date == today
    streak_alive = user.last_reward_date in (today, today - timedelta(days=1))
    current = user.streak if streak_alive else 0
    # Next claim (today if not claimed yet, otherwise tomorrow) continues the streak.
    return {
        "points": user.points,
        "streak": current,
        "claimed_today": claimed,
        "next_points": daily_points(current + 1, _multiplier(user, now)),
    }


async def register_referral(session: AsyncSession, user: User) -> None:
    """Called right after a new user with referred_by_id is created."""
    if user.referred_by_id is None or user.referred_by_id == user.id:
        return
    session.add(Referral(referrer_id=user.referred_by_id, referred_id=user.id))
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()


@dataclass(slots=True)
class QualifyResult:
    referrer: User
    points: int
    # v8: invite milestones reached with this friend: [(friends, premium days)]
    milestones: list[tuple[int, int]] | None = None


async def qualify_referral(
    session: AsyncSession, settings: Settings, user: User, now: datetime | None = None
) -> QualifyResult | None:
    """Pay the referrer as soon as the invited person accepts the rules (v8: no "come back
    another day" step). Only brand-new Telegram accounts get a referrer, and a referral
    pays once; REFERRAL_DAILY_CAP still limits rewards per referrer per day."""
    if user.referred_by_id is None or not user.is_registered or user.is_banned_now():
        return None
    referral = await session.scalar(
        select(Referral).where(Referral.referred_id == user.id, Referral.status == REFERRAL_PENDING)
    )
    if referral is None:
        return None
    now = now or utcnow()
    referrer = await user_repo.get_by_id(session, referral.referrer_id)
    if referrer is None or referrer.is_banned_now():
        return None
    paid_today = await session.scalar(
        select(func.count(Referral.id)).where(
            Referral.referrer_id == referrer.id,
            Referral.status == REFERRAL_QUALIFIED,
            Referral.qualified_at >= tashkent_day_start(now),
        )
    )
    if int(paid_today or 0) >= settings.referral_daily_cap:
        return None  # stays pending, may qualify on another day
    referral.status = REFERRAL_QUALIFIED
    referral.qualified_at = now
    referrer.points += settings.referral_bonus_points
    await session.commit()
    logger.info("referral id=%s qualified, referrer id=%s", referral.id, referrer.id)
    reached = await grant_milestones(session, settings, referrer)
    return QualifyResult(referrer, settings.referral_bonus_points, reached)


async def _qualified_count(session: AsyncSession, user_id: int) -> int:
    return int(await session.scalar(
        select(func.count(Referral.id)).where(Referral.referrer_id == user_id, Referral.status == REFERRAL_QUALIFIED)
    ) or 0)


async def grant_milestones(session: AsyncSession, settings: Settings, user: User) -> list[tuple[int, int]]:
    """v8: Premium days for every invite milestone reached (each level once). -> newly reached."""
    from app.database.models import ReferralReward

    milestones = settings.referral_milestone_list
    if not milestones:
        return []
    qualified = await _qualified_count(session, user.id)
    have = set((await session.execute(
        select(ReferralReward.level).where(ReferralReward.user_id == user.id)
    )).scalars())
    reached: list[tuple[int, int]] = []
    for friends, days in milestones:
        if qualified < friends or friends in have:
            continue
        session.add(ReferralReward(user_id=user.id, level=friends, days=days))
        try:
            await session.flush()
        except IntegrityError:  # granted by a parallel request
            await session.rollback()
            await session.refresh(user)
            continue
        from app.database.models import SOURCE_REFERRAL

        await billing_service.extend_premium(session, user, days, SOURCE_REFERRAL)
        await session.commit()
        reached.append((friends, days))
        logger.info("invite milestone %s reached by user id=%s: +%sd Premium", friends, user.id, days)
    return reached


async def referral_stats(session: AsyncSession, user: User, settings: Settings | None = None) -> dict:
    rows = await session.execute(
        select(Referral.status, func.count(Referral.id)).where(Referral.referrer_id == user.id).group_by(Referral.status)
    )
    counts = {status: int(n) for status, n in rows}
    stats = {"invited": sum(counts.values()), "qualified": counts.get(REFERRAL_QUALIFIED, 0)}
    if settings is not None:
        from app.database.models import ReferralReward

        have = set((await session.execute(
            select(ReferralReward.level).where(ReferralReward.user_id == user.id)
        )).scalars())
        levels = [{"friends": f, "days": d, "done": f in have} for f, d in settings.referral_milestone_list]
        nxt = next((lv for lv in levels if not lv["done"]), None)
        stats["milestones"] = levels
        stats["next"] = nxt
    return stats


def redeem_offer(settings: Settings) -> tuple[int, int]:
    """v20: (points, days) of a Premium week for points - the same price as in the shop."""
    from app.services import shop_service

    plan = billing_service.plan_by_code("1w")
    cost = shop_service.tier_price(settings, "premium", "1w") * shop_service.POINTS_PER_STAR
    return max(cost, settings.points_premium_cost), billing_service.plan_days(settings, plan)


async def redeem_premium(session: AsyncSession, settings: Settings, user: User) -> bool:
    cost, days = redeem_offer(settings)
    if user.points < cost:
        return False
    user.points -= cost
    # The Subscription row (source=points) is the record of this exchange.
    await billing_service.extend_premium(session, user, days, SOURCE_POINTS)
    await session.commit()
    return True
