"""v5 "luxury" layer: gifts, profile views, spotlight boosts, leaderboards, private notes,
the daily lucky spin, badges and levels."""

from __future__ import annotations

import logging
import math
import random
from datetime import timedelta

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.text import clean_text, contains_link, tashkent_date
from app.database.base import utcnow
from app.database.models import DailyUsage, Gift, PersonNote, ProfileView, User, UserProfile
from app.database.repositories import chat_repo, user_repo
from app.services import profile_service
from app.services.errors import ServiceError

logger = logging.getLogger(__name__)
_rng = random.SystemRandom()

# code -> (price in points, Premium only)
# v10: prices raised (~+35%) and 8 new gifts; the catalog is shown in this order.
GIFTS: dict[str, tuple[int, bool]] = {
    "rose": (15, False),
    "coffee": (20, False),
    "chocolate": (25, False),
    "balloon": (30, False),
    "star": (35, False),
    "heart": (40, False),
    "cake": (55, False),
    "teddy": (80, False),
    "bouquet": (95, False),
    "rocket": (120, False),
    "trophy": (140, False),
    "diamond": (160, True),
    "unicorn": (190, True),
    "crown": (260, True),
    "ring": (320, True),
    "castle": (450, True),
    # v17: 12 more gifts for points ...
    "lollipop": (18, False),
    "icecream": (22, False),
    "sunflower": (28, False),
    "kitten": (45, False),
    "panda": (65, False),
    "guitar": (85, False),
    "camera": (100, False),
    "lipstick": (110, False),
    "headphones": (130, False),
    "sportscar": (220, True),
    "yacht": (380, True),
    "jet": (520, True),
    # ... and 4 rare ones (v20: for points too - every gift is bought with points only)
    "dragon": (700, True),
    "peacock": (1000, True),
    "galaxy": (1500, True),
    "treasure": (2200, True),
}
# v20: no gift is sold for Stars any more (kept empty for old invoices / imports).
STAR_ONLY: dict[str, int] = {}


def stars_price(gift: str) -> int:
    if gift in STAR_ONLY:
        return STAR_ONLY[gift]
    return max(1, -(-GIFTS[gift][0] // 10))


def points_price(user: User, gift: str, settings=None) -> int:
    """Points price after the tier discount (Pro 5% ... VIP+ 30%)."""
    from app.core import plans
    from app.core.config import get_settings

    base = GIFTS[gift][0]
    discount = plans.of(settings or get_settings(), user).gift_discount
    return max(1, round(base * (100 - discount) / 100))
BOOST_MINUTES = 30
BOOST_COST = 60
BOOST_COST_PREMIUM = 30
SPINS_FREE, SPINS_PREMIUM = 1, 2
SPIN_PRIZES = (5, 10, 15, 20, 30, 50, 100)
SPIN_WEIGHTS = (25, 25, 18, 14, 10, 6, 2)
NOTE_MAX = 200
VIEWS_DAYS = 30
LEADERBOARD_SIZE = 20
LEADERBOARDS = ("rating", "chats", "gifts")


async def _target(session: AsyncSession, user: User, other_id: int) -> User:
    if other_id == user.id:
        raise ServiceError("self", 409)
    other = await user_repo.get_by_id(session, other_id)
    if other is None or not other.is_registered or other.is_banned_now():
        raise ServiceError("not_found", 404)
    if await chat_repo.is_blocked_between(session, user.id, other_id):
        raise ServiceError("not_found", 404)
    return other


async def _spend(session: AsyncSession, user: User, cost: int) -> None:
    """Take `cost` points atomically (two taps at once cannot overspend)."""
    result = await session.execute(
        update(User).where(User.id == user.id, User.points >= cost).values(points=User.points - cost)
    )
    if result.rowcount == 0:
        await session.rollback()
        raise ServiceError("not_enough_points", 409)
    await session.refresh(user, attribute_names=["points"])


# ------------------------------------------------------------------ gifts

GIFT_MAX_COUNT = 99  # v24.2: several of one gift in one go (chat gift sheet)


async def send_gift(session: AsyncSession, user: User, other_id: int, gift: str, anonymous: bool, count: int = 1) -> Gift:
    """Send `count` of one gift at once: the whole price is taken in one atomic step."""
    if gift not in GIFTS:
        raise ServiceError("invalid")
    if isinstance(count, bool) or not isinstance(count, int) or not 1 <= count <= GIFT_MAX_COUNT:
        raise ServiceError("invalid")
    _, premium_only = GIFTS[gift]
    premium = user.has_premium()
    if (premium_only or anonymous) and not premium:
        raise ServiceError("premium_required", 402)
    await _target(session, user, other_id)
    await _spend(session, user, points_price(user, gift) * count)
    rows = [Gift(from_id=user.id, to_id=other_id, gift=gift, anonymous=bool(anonymous)) for _ in range(count)]
    session.add_all(rows)
    await session.commit()
    return rows[0]


async def gift_shelf(session: AsyncSession, user_id: int) -> dict:
    rows = await session.execute(
        select(Gift.gift, func.count(Gift.id)).where(Gift.to_id == user_id).group_by(Gift.gift)
    )
    counts = {g: n for g, n in rows if g in GIFTS}
    return {"total": sum(counts.values()), "counts": counts}


async def gift_inbox(session: AsyncSession, user_id: int, limit: int = 30) -> list[dict]:
    rows = await session.execute(
        select(Gift).where(Gift.to_id == user_id).order_by(Gift.created_at.desc(), Gift.id.desc()).limit(limit)
    )
    return [
        {"id": g.id, "gift": g.gift, "from_id": None if g.anonymous else g.from_id, "anonymous": g.anonymous,
         "created": g.created_at.isoformat()}
        for g in rows.scalars()
    ]


async def give_gift(session: AsyncSession, from_id: int, to_id: int, gift: str, anonymous: bool) -> Gift:
    """v17: a gift paid with Stars (the shop checked the receiver before the payment)."""
    row = Gift(from_id=from_id, to_id=to_id, gift=gift, anonymous=bool(anonymous))
    session.add(row)
    await session.commit()
    return row


def gift_catalog(user: User | None = None) -> list[dict]:
    return [{"code": code, "price": (points_price(user, code) if user is not None and price else price),
             "base": price, "premium": prem, "stars": stars_price(code), "stars_only": code in STAR_ONLY}
            for code, (price, prem) in GIFTS.items()]


# ------------------------------------------------------------ profile views

async def record_view(session: AsyncSession, viewer: User, viewed_id: int) -> bool:
    """Count one view per person per day. Premium incognito viewers leave no trace."""
    if viewer.id == viewed_id:
        return False
    mine = await profile_service.get_profile(session, viewer.id)
    if mine is not None and mine.incognito and viewer.has_premium():
        return False
    session.add(ProfileView(viewer_id=viewer.id, viewed_id=viewed_id, day=tashkent_date(utcnow())))
    try:
        await session.flush()
    except IntegrityError:
        await session.rollback()
        return False
    profile = await profile_service.ensure_profile(session, viewed_id)
    profile.views = (profile.views or 0) + 1
    await session.commit()
    return True


async def viewers(session: AsyncSession, user: User) -> dict:
    """Recent visitors. Everyone sees the counts; the list itself is a Premium perk."""
    since = utcnow() - timedelta(days=VIEWS_DAYS)
    week = utcnow() - timedelta(days=7)
    total = await session.scalar(
        select(func.count(ProfileView.id)).where(ProfileView.viewed_id == user.id, ProfileView.created_at >= since)
    )
    last_week = await session.scalar(
        select(func.count(ProfileView.id)).where(ProfileView.viewed_id == user.id, ProfileView.created_at >= week)
    )
    items: list[dict] = []
    if user.has_premium():
        rows = await session.execute(
            select(ProfileView.viewer_id, func.max(ProfileView.created_at))
            .where(ProfileView.viewed_id == user.id, ProfileView.created_at >= since)
            .group_by(ProfileView.viewer_id)
            .order_by(func.max(ProfileView.created_at).desc())
            .limit(50)
        )
        items = [{"id": vid, "at": (at.isoformat() if hasattr(at, "isoformat") else str(at))} for vid, at in rows]
    return {"total": total or 0, "week": last_week or 0, "items": items, "locked": not user.has_premium()}


# ------------------------------------------------------------------ boost

def boost_cost(user: User) -> int:
    return BOOST_COST_PREMIUM if user.has_premium() else BOOST_COST


async def boost(session: AsyncSession, user: User) -> UserProfile:
    """Spotlight: shown first in "People online" with a glow for 30 minutes (stacks)."""
    profile = await profile_service.ensure_profile(session, user.id)
    if not profile.nickname:
        raise ServiceError("nickname_required", 409)
    # v17: a boost bought with Stars in the shop is used first, then points.
    used_credit = await session.execute(
        update(User).where(User.id == user.id, User.boost_credits > 0).values(boost_credits=User.boost_credits - 1)
    )
    if used_credit.rowcount == 0:
        await _spend(session, user, boost_cost(user))
    else:
        await session.refresh(user, attribute_names=["boost_credits"])
    profile = await profile_service.ensure_profile(session, user.id)
    start = max(utcnow(), profile.boost_until) if profile.boost_until else utcnow()
    profile.boost_until = start + timedelta(minutes=BOOST_MINUTES)
    await session.commit()
    return profile


# ------------------------------------------------------------ leaderboard

async def leaderboard(session: AsyncSession, kind: str) -> list[tuple[int, int]]:
    """[(user_id, score)] for open profiles only (nickname set, not incognito)."""
    if kind not in LEADERBOARDS:
        raise ServiceError("invalid")
    visible = (
        select(UserProfile.user_id)
        .join(User, User.id == UserProfile.user_id)
        .where(UserProfile.nickname != "", UserProfile.incognito.is_(False), User.is_banned.is_(False),
               User.terms_accepted_at.is_not(None))
    )
    if kind == "chats":
        rows = await session.execute(
            select(User.id, User.chats_count).where(User.id.in_(visible), User.chats_count > 0)
            .order_by(User.chats_count.desc(), User.id).limit(LEADERBOARD_SIZE)
        )
    elif kind == "rating":
        rows = await session.execute(
            select(UserProfile.user_id, UserProfile.rating_up).where(
                UserProfile.user_id.in_(visible),
                UserProfile.rating_up + UserProfile.rating_down >= profile_service.RATING_MIN_VOTES,
                UserProfile.rating_up > 0,
            ).order_by(UserProfile.rating_up.desc(), UserProfile.rating_down, UserProfile.user_id).limit(LEADERBOARD_SIZE)
        )
    else:
        since = utcnow() - timedelta(days=30)
        rows = await session.execute(
            select(Gift.to_id, func.count(Gift.id)).where(Gift.to_id.in_(visible), Gift.created_at >= since)
            .group_by(Gift.to_id).order_by(func.count(Gift.id).desc(), Gift.to_id).limit(LEADERBOARD_SIZE)
        )
    return [(uid, int(score)) for uid, score in rows]


# ------------------------------------------------------------------ notes

async def get_note(session: AsyncSession, owner_id: int, person_id: int) -> str:
    row = await session.scalar(
        select(PersonNote).where(PersonNote.owner_id == owner_id, PersonNote.person_id == person_id)
    )
    return row.text if row else ""


async def set_note(session: AsyncSession, user: User, person_id: int, text: str) -> str:
    if not user.has_premium():
        raise ServiceError("premium_required", 402)
    await _target(session, user, person_id)
    text = clean_text(str(text or ""), NOTE_MAX)
    if len(text) > NOTE_MAX:
        raise ServiceError("too_long")
    if text and contains_link(text):
        raise ServiceError("links_blocked")
    row = await session.scalar(
        select(PersonNote).where(PersonNote.owner_id == user.id, PersonNote.person_id == person_id)
    )
    if not text:
        if row is not None:
            await session.delete(row)
    elif row is None:
        session.add(PersonNote(owner_id=user.id, person_id=person_id, text=text))
    else:
        row.text = text
    await session.commit()
    return text


# ------------------------------------------------------------------- spin

def spins_allowed(user: User) -> int:
    from app.core import plans
    from app.core.config import get_settings

    return plans.of(get_settings(), user).spins  # v17: by tier


async def spin_status(session: AsyncSession, user: User) -> dict:
    row = await profile_service.usage_today(session, user.id)
    used = row.spins if row else 0
    allowed = spins_allowed(user)
    extra = user.spin_credits or 0  # v17: spins bought with Stars
    return {"left": max(0, allowed - used) + extra, "allowed": allowed, "extra": extra,
            "prizes": list(SPIN_PRIZES), "points": user.points}


async def spin(session: AsyncSession, user: User) -> dict:
    """Server-side lucky spin: 1 a day (Premium: 2). The prize is drawn here, never by the client."""
    allowed = spins_allowed(user)
    row = await profile_service.usage_today(session, user.id)
    if row is None:
        row = DailyUsage(user_id=user.id, day=tashkent_date(utcnow()), searches=0, invites=0, spins=0)
        session.add(row)
        try:
            await session.flush()
        except IntegrityError:
            await session.rollback()
            row = await profile_service.usage_today(session, user.id)
    result = await session.execute(
        update(DailyUsage).where(DailyUsage.id == row.id, DailyUsage.spins < allowed).values(spins=DailyUsage.spins + 1)
    )
    if result.rowcount == 0:
        # v17: the daily spins are used - a bought spin, if there is one
        result = await session.execute(
            update(User).where(User.id == user.id, User.spin_credits > 0).values(spin_credits=User.spin_credits - 1)
        )
        if result.rowcount == 0:
            await session.rollback()
            raise ServiceError("spin_used", 409)
    index = _rng.choices(range(len(SPIN_PRIZES)), weights=SPIN_WEIGHTS)[0]
    prize = SPIN_PRIZES[index]
    await session.execute(update(User).where(User.id == user.id).values(points=User.points + prize))
    await session.commit()
    await session.refresh(user, attribute_names=["points", "spin_credits"])
    status = await spin_status(session, user)
    return {"prize": prize, "index": index, **status}


# --------------------------------------------------------- badges & level

BADGES = ("first_chat", "talker", "legend", "writer", "social", "loved", "gifted", "famous", "premium", "veteran")


def level_of(user: User, profile: UserProfile | None, gifts: int = 0) -> dict:
    xp = user.chats_count * 10 + user.messages_sent + (profile.rating_up * 5 if profile else 0) + gifts * 5
    level = int(math.sqrt(xp / 25)) + 1
    floor_xp, next_xp = 25 * (level - 1) ** 2, 25 * level ** 2
    return {"level": level, "xp": xp, "floor": floor_xp, "next": next_xp,
            "progress": round(100 * (xp - floor_xp) / max(1, next_xp - floor_xp))}


def badges_of(user: User, profile: UserProfile | None, friends: int, gifts: int) -> list[str]:
    rating = profile_service.rating_of(profile)
    votes = (profile.rating_up + profile.rating_down) if profile else 0
    checks = {
        "first_chat": user.chats_count >= 1,
        "talker": user.chats_count >= 25,
        "legend": user.chats_count >= 200,
        "writer": user.messages_sent >= 500,
        "social": friends >= 5,
        "loved": rating is not None and rating >= 90 and votes >= 10,
        "gifted": gifts >= 5,
        "famous": bool(profile and profile.views >= 100),
        "premium": user.has_premium(),
        "veteran": utcnow() - user.created_at >= timedelta(days=90),
    }
    return [b for b in BADGES if checks[b]]


async def showcase(session: AsyncSession, user: User, profile: UserProfile | None) -> dict:
    """Badges, level and gift shelf of one person (used on the person sheet and own profile)."""
    friends = len(await profile_service.friend_ids(session, user.id))
    shelf = await gift_shelf(session, user.id)
    return {
        "badges": badges_of(user, profile, friends, shelf["total"]),
        "level": level_of(user, profile, shelf["total"]),
        "gifts": shelf,
        "friends": friends,
    }


__all__ = [name for name in dir() if not name.startswith("_")]
