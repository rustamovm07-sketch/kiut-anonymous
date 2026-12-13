"""Open chat profiles, friends, chat ratings and free-plan daily limits."""

from __future__ import annotations

import logging
from datetime import timezone

from sqlalchemy import and_, delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.text import TASHKENT_TZ, clean_text, contains_link, tashkent_date
from app.database.base import utcnow
from app.database.models import AnonymousMatch, ChatRating, DailyUsage, FriendLike, User, UserProfile
from app.database.repositories import chat_repo, user_repo
from app.core import kiut
from app.services.dating_service import FACULTIES  # noqa: F401  (re-exported for older imports)
from app.services.errors import ServiceError

logger = logging.getLogger(__name__)

AVATARS = (
    "mask", "fox", "cat", "owl", "panda", "bear", "rabbit", "tiger", "koala", "penguin",
    "alien", "robot", "ghost", "unicorn", "dragon", "star", "moon", "fire", "rocket", "crown",
)
PREMIUM_AVATARS = frozenset({"unicorn", "dragon", "crown", "rocket"})
COLORS = ("violet", "blue", "pink", "emerald", "cyan", "amber", "rose", "indigo")
INTERESTS = (
    "music", "movies", "games", "sport", "football", "fitness", "it", "startups", "books", "travel",
    "art", "photo", "anime", "memes", "food", "fashion", "science", "languages", "cars", "nature",
)
MAX_INTERESTS = 8
NICK_MIN, NICK_MAX, BIO_MAX = 2, 24, 160
RATING_MIN_VOTES = 3

# v5 luxury profile options
MOODS = ("happy", "chill", "inlove", "bored", "study", "party", "sleepy", "hungry", "sad", "excited", "busy", "gaming")
LOOKING_FOR = ("friends", "talk", "study", "dating", "games", "networking")
MAX_LOOKING_FOR = 3
STATUS_MAX = 40
COVERS = ("classic", "midnight", "ocean", "forest", "sunset", "aurora", "gold", "holo", "nebula", "flame")
PREMIUM_COVERS = frozenset({"aurora", "gold", "holo", "nebula", "flame"})
FRAMES = ("none", "gold", "neon", "holo", "fire", "ice", "diamond")  # every frame but "none" is Premium


# ----------------------------------------------------------------- profile

async def get_profile(session: AsyncSession, user_id: int) -> UserProfile | None:
    return await session.get(UserProfile, user_id)


async def ensure_profile(session: AsyncSession, user_id: int) -> UserProfile:
    profile = await session.get(UserProfile, user_id)
    if profile is not None:
        return profile
    values = dict(user_id=user_id, nickname="", avatar="mask", color="violet", bio="", interests="",
                  visible_online=True, notify_searches=False, incognito=False, rating_up=0, rating_down=0,
                  status="", looking_for="", cover="classic", frame="none", name_glow=False, views=0,
                  open_chats=True)
    dialect = session.get_bind().dialect.name
    if dialect in ("sqlite", "postgresql"):
        # v17: two requests of one person at once (app start) both created the row ->
        # "UNIQUE constraint failed: user_profiles.user_id". Insert-if-missing is race free.
        if dialect == "sqlite":
            from sqlalchemy.dialects.sqlite import insert
        else:
            from sqlalchemy.dialects.postgresql import insert
        await session.execute(insert(UserProfile).values(**values).on_conflict_do_nothing(index_elements=["user_id"]))
        profile = await session.get(UserProfile, user_id, populate_existing=True)
        if profile is not None:
            return profile
    profile = UserProfile(**values)
    session.add(profile)
    await session.flush()
    return profile


def interests_of(profile: UserProfile | None) -> list[str]:
    if profile is None or not profile.interests:
        return []
    return [i for i in profile.interests.split(",") if i in INTERESTS]


def looking_for_of(profile: UserProfile | None) -> list[str]:
    if profile is None or not profile.looking_for:
        return []
    return [i for i in profile.looking_for.split(",") if i in LOOKING_FOR]


def is_boosted(profile: UserProfile | None) -> bool:
    return bool(profile is not None and profile.boost_until is not None and profile.boost_until > utcnow())


def style_of(profile: UserProfile | None, user: User) -> dict:
    """Mood, status, goals and look. Premium-only looks fall back to the defaults when Premium ends."""
    premium = user.has_premium()
    p = profile
    cover = p.cover if p and p.cover in COVERS else "classic"
    if cover in PREMIUM_COVERS and not premium:
        cover = "classic"
    frame = p.frame if p and p.frame in FRAMES and premium else "none"
    return {
        "mood": p.mood if p and p.mood in MOODS else None,
        "status": p.status if p else "",
        "looking_for": looking_for_of(p),
        "cover": cover,
        "frame": frame,
        "name_glow": bool(p and p.name_glow and premium),
        "boosted": is_boosted(p),
    }


def photo_url(profile: UserProfile | None) -> str | None:
    """Public URL of the profile photo (v6). File names are random, so the URL cannot be guessed."""
    return f"/media/photos/{profile.photo}" if profile is not None and profile.photo else None


def completeness(profile: UserProfile | None) -> int:
    if profile is None:
        return 0
    parts = [bool(profile.nickname), profile.avatar != "mask" or bool(profile.photo), bool(profile.gender),
             bool(profile.course), bool(profile.faculty), bool(profile.bio), len(interests_of(profile)) >= 3]
    return round(100 * sum(parts) / len(parts))


def rating_of(profile: UserProfile | None) -> int | None:
    """Share of thumbs up in percent, once there are enough votes."""
    if profile is None:
        return None
    total = profile.rating_up + profile.rating_down
    if total < RATING_MIN_VOTES:
        return None
    return round(100 * profile.rating_up / total)


def own_profile(profile: UserProfile | None, user: User) -> dict:
    p = profile
    return {
        "nickname": p.nickname if p else "",
        "avatar": p.avatar if p else "mask",
        "color": p.color if p else "violet",
        "gender": p.gender if p else None,
        "course": p.course if p else None,
        "faculty": p.faculty if p else None,
        "bio": p.bio if p else "",
        "interests": interests_of(p),
        "visible_online": p.visible_online if p else True,
        "notify_searches": p.notify_searches if p else False,
        "open_chats": p.open_chats if p else True,
        "photo": photo_url(p),
        "incognito": bool(p and p.incognito and user.has_premium()),
        "rating": rating_of(p),
        "votes": (p.rating_up + p.rating_down) if p else 0,
        "completeness": completeness(p),
        "premium": user.has_premium(),
        "views": p.views if p else 0,
        "boost_until": p.boost_until.isoformat() if p and is_boosted(p) else None,
        **style_of(p, user),
    }


def public_card(profile: UserProfile | None, user: User, viewer_interests: list[str] | None = None) -> dict:
    """What another person sees. Incognito (Premium) hides everything but the fact."""
    premium = user.has_premium()
    if profile is not None and profile.incognito and premium:
        return {"id": user.id, "incognito": True, "premium": True}
    mine = set(viewer_interests or [])
    interests = interests_of(profile)
    return {
        "id": user.id,
        "incognito": False,
        "nickname": (profile.nickname if profile and profile.nickname else None),
        "avatar": profile.avatar if profile else "mask",
        "color": profile.color if profile else "violet",
        "photo": photo_url(profile),
        "gender": profile.gender if profile else None,
        "course": profile.course if profile else None,
        "faculty": profile.faculty if profile else None,
        "bio": profile.bio if profile else "",
        "interests": interests,
        "common": [i for i in interests if i in mine],
        "rating": rating_of(profile),
        "chats": user.chats_count,
        "premium": premium,
        "language": user.language,
        **style_of(profile, user),
    }


async def update_profile(session: AsyncSession, user: User, data: dict) -> UserProfile:
    profile = await ensure_profile(session, user.id)
    premium = user.has_premium()
    if "nickname" in data:
        nick = " ".join(clean_text(data["nickname"] or "", NICK_MAX).split())
        if not nick:  # v21: a nickname is required (it can be changed, never removed)
            raise ServiceError("nickname_required")
        if not (NICK_MIN <= len(nick) <= NICK_MAX):
            raise ServiceError("nickname")
        if contains_link(nick) or "@" in nick:
            raise ServiceError("links_blocked")
        profile.nickname = nick
    if "avatar" in data:
        if data["avatar"] not in AVATARS:
            raise ServiceError("invalid")
        if data["avatar"] in PREMIUM_AVATARS and not premium:
            raise ServiceError("premium_required", 402)
        profile.avatar = data["avatar"]
    if "color" in data:
        if data["color"] not in COLORS:
            raise ServiceError("invalid")
        profile.color = data["color"]
    if "gender" in data:
        if data["gender"] not in ("m", "f", None):
            raise ServiceError("invalid")
        profile.gender = data["gender"]
    if "course" in data:
        course = data["course"]
        if course is not None and (not isinstance(course, int) or not 1 <= course <= 6):
            raise ServiceError("invalid")
        profile.course = course
    if "faculty" in data:
        if data["faculty"] is not None and not kiut.is_valid_faculty(data["faculty"]):
            raise ServiceError("invalid")
        profile.faculty = data["faculty"]
    if "bio" in data:
        bio = clean_text(data["bio"], BIO_MAX)
        if len(bio) > BIO_MAX:
            raise ServiceError("too_long")
        if bio and contains_link(bio):
            raise ServiceError("links_blocked")
        profile.bio = bio
    if "interests" in data:
        raw = data["interests"]
        if not isinstance(raw, list):
            raise ServiceError("invalid")
        chosen = [i for i in dict.fromkeys(raw) if i in INTERESTS]
        if len(chosen) > MAX_INTERESTS:
            raise ServiceError("too_many")
        profile.interests = ",".join(chosen)
    if "mood" in data:
        if data["mood"] is not None and data["mood"] not in MOODS:
            raise ServiceError("invalid")
        profile.mood = data["mood"]
    if "status" in data:
        status = clean_text(str(data["status"] or ""), STATUS_MAX).replace("\n", " ").strip()
        if len(status) > STATUS_MAX:
            raise ServiceError("too_long")
        if status and (contains_link(status) or "@" in status):
            raise ServiceError("links_blocked")
        profile.status = status
    if "looking_for" in data:
        raw = data["looking_for"]
        if not isinstance(raw, list):
            raise ServiceError("invalid")
        chosen = [i for i in dict.fromkeys(raw) if i in LOOKING_FOR]
        if len(chosen) > MAX_LOOKING_FOR:
            raise ServiceError("too_many")
        profile.looking_for = ",".join(chosen)
    if "cover" in data:
        if data["cover"] not in COVERS:
            raise ServiceError("invalid")
        if data["cover"] in PREMIUM_COVERS and not premium:
            raise ServiceError("premium_required", 402)
        profile.cover = data["cover"]
    if "frame" in data:
        if data["frame"] not in FRAMES:
            raise ServiceError("invalid")
        if data["frame"] != "none" and not premium:
            raise ServiceError("premium_required", 402)
        profile.frame = data["frame"]
    if isinstance(data.get("name_glow"), bool):
        if data["name_glow"] and not premium:
            raise ServiceError("premium_required", 402)
        profile.name_glow = data["name_glow"]
    for flag in ("visible_online", "notify_searches", "open_chats"):
        if isinstance(data.get(flag), bool):
            setattr(profile, flag, data[flag])
    if isinstance(data.get("incognito"), bool):
        if data["incognito"] and not premium:
            raise ServiceError("premium_required", 402)
        profile.incognito = data["incognito"]
    await session.commit()
    return profile


async def profiles_for(session: AsyncSession, user_ids: list[int]) -> dict[int, UserProfile]:
    if not user_ids:
        return {}
    rows = await session.execute(select(UserProfile).where(UserProfile.user_id.in_(user_ids)))
    return {p.user_id: p for p in rows.scalars()}


def contact_of(user: User) -> dict:
    """Telegram contact shared after both people agreed."""
    if user.username:
        return {"username": user.username, "link": f"https://t.me/{user.username}"}
    return {"username": None, "link": f"tg://user?id={user.telegram_id}"}


# ----------------------------------------------------------------- friends

async def friend_ids(session: AsyncSession, user_id: int) -> list[int]:
    back = select(FriendLike.from_id).where(FriendLike.to_id == user_id)
    rows = await session.execute(
        select(FriendLike.to_id).where(FriendLike.from_id == user_id, FriendLike.to_id.in_(back))
    )
    return [r[0] for r in rows]


async def is_friend(session: AsyncSession, a: int, b: int) -> bool:
    count = await session.scalar(
        select(func.count(FriendLike.id)).where(
            ((FriendLike.from_id == a) & (FriendLike.to_id == b)) | ((FriendLike.from_id == b) & (FriendLike.to_id == a))
        )
    )
    return (count or 0) == 2


def friends_limit(settings: Settings, user: User) -> int:
    from app.core import plans

    return plans.of(settings, user).friends  # v17: by tier


async def add_friend(session: AsyncSession, settings: Settings, user: User, other_id: int) -> str:
    """-> "requested" (waiting for the other side) or "friends" (mutual now)."""
    if other_id == user.id:
        raise ServiceError("self", 409)
    other = await user_repo.get_by_id(session, other_id)
    if other is None or other.is_banned_now():
        raise ServiceError("not_found", 404)
    if await chat_repo.is_blocked_between(session, user.id, other_id):
        raise ServiceError("not_found", 404)
    if len(await friend_ids(session, user.id)) >= friends_limit(settings, user):
        raise ServiceError("friends_limit", 402 if not user.has_premium() else 409)
    exists = await session.scalar(
        select(FriendLike.id).where(FriendLike.from_id == user.id, FriendLike.to_id == other_id)
    )
    if exists is None:
        session.add(FriendLike(from_id=user.id, to_id=other_id))
        try:
            await session.commit()
        except IntegrityError:
            await session.rollback()
    back = await session.scalar(
        select(FriendLike.id).where(FriendLike.from_id == other_id, FriendLike.to_id == user.id)
    )
    return "friends" if back is not None else "requested"


async def remove_friend(session: AsyncSession, user: User, other_id: int) -> None:
    await session.execute(
        delete(FriendLike).where(
            ((FriendLike.from_id == user.id) & (FriendLike.to_id == other_id))
            | ((FriendLike.from_id == other_id) & (FriendLike.to_id == user.id))
        )
    )
    await session.commit()


async def friend_requests(session: AsyncSession, user_id: int) -> list[int]:
    """People who asked `user_id` to be friends and are still waiting."""
    mine = select(FriendLike.to_id).where(FriendLike.from_id == user_id)
    rows = await session.execute(
        select(FriendLike.from_id).where(FriendLike.to_id == user_id, FriendLike.from_id.not_in(mine))
        .order_by(FriendLike.created_at.desc()).limit(50)
    )
    return [r[0] for r in rows]


# ----------------------------------------------------------------- ratings

async def rate_chat(session: AsyncSession, user: User, match_id: int, value: int) -> None:
    if value not in (1, -1):
        raise ServiceError("invalid")
    match = await session.get(AnonymousMatch, match_id)
    if match is None or not match.has_participant(user.id):
        raise ServiceError("not_found", 404)
    partner_id = match.partner_of(user.id)
    if partner_id is None:
        raise ServiceError("not_found", 404)
    session.add(ChatRating(match_id=match_id, rater_id=user.id, rated_id=partner_id, value=value))
    try:
        await session.flush()
    except IntegrityError:
        await session.rollback()
        raise ServiceError("already_rated", 409)
    profile = await ensure_profile(session, partner_id)
    if value > 0:
        profile.rating_up += 1
    else:
        profile.rating_down += 1
    await session.commit()


# ------------------------------------------------------------- daily usage

async def usage_today(session: AsyncSession, user_id: int) -> DailyUsage | None:
    return await session.scalar(
        select(DailyUsage).where(DailyUsage.user_id == user_id, DailyUsage.day == tashkent_date(utcnow()))
    )


def hour_key(moment=None) -> str:
    """Tashkent clock hour, e.g. "2026-12-07T14" (free search limit window)."""
    local = (moment or utcnow()).astimezone(TASHKENT_TZ)
    return local.strftime("%Y-%m-%dT%H")


def next_hour_reset(moment=None):
    """UTC moment when the current Tashkent clock hour ends."""
    from datetime import timedelta

    local = (moment or utcnow()).astimezone(TASHKENT_TZ)
    return (local.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)).astimezone(timezone.utc)


def _hour_used(row: DailyUsage | None) -> int:
    if row is None or row.search_hour != hour_key():
        return 0
    return row.hour_searches or 0


async def consume(session: AsyncSession, settings: Settings, user: User, kind: str) -> bool:
    """Count one search / invite. Free users above their limit get False (nothing counted).

    Searches: free users get ``free_hourly_searches`` per Tashkent clock hour
    (and never more than ``free_daily_searches`` a day); Premium is unlimited.
    """
    limit = {"searches": settings.free_daily_searches, "invites": settings.free_daily_invites}[kind]
    row = await usage_today(session, user.id)
    if row is None:
        row = DailyUsage(user_id=user.id, day=tashkent_date(utcnow()), searches=0, invites=0, spins=0)
        session.add(row)
        try:
            await session.flush()
        except IntegrityError:
            await session.rollback()
            row = await usage_today(session, user.id)
    used = getattr(row, kind) or 0
    premium = user.has_premium()
    if kind == "searches":
        hour_used = _hour_used(row)
        if not premium and (hour_used >= settings.free_hourly_searches or used >= limit):
            await session.commit()
            return False
        row.search_hour = hour_key()
        row.hour_searches = hour_used + 1
    elif not premium and used >= limit:
        await session.commit()
        return False
    setattr(row, kind, used + 1)
    await session.commit()
    return True


async def limits(session: AsyncSession, settings: Settings, user: User) -> dict:
    from app.core import plans

    _perks = plans.of(settings, user)  # v17: limits by tier
    row = await usage_today(session, user.id)
    premium = user.has_premium()
    hour_used = _hour_used(row)
    return {
        "premium": premium,
        "searches_used": row.searches if row else 0,
        "searches_limit": None if premium else settings.free_daily_searches,
        "hour_searches_used": hour_used,
        "hour_searches_limit": None if premium else settings.free_hourly_searches,
        "searches_left": None if premium else max(
            0,
            min(settings.free_hourly_searches - hour_used,
                settings.free_daily_searches - (row.searches if row else 0)),
        ),
        "searches_reset_at": next_hour_reset().isoformat(),
        "invites_used": row.invites if row else 0,
        "invites_limit": None if premium else settings.free_daily_invites,
        "friends_limit": friends_limit(settings, user),
        "chats_limit": _perks.active_chats,
        "voice_seconds": _perks.voice_seconds,
        "tier": plans.tier_of(user),
    }


async def alert_candidates(session: AsyncSession, exclude: set[int], limit: int = 30) -> list[int]:
    """Users who asked for a ping when someone is looking for a chat partner."""
    from datetime import timedelta

    now = utcnow()
    rows = await session.execute(
        select(UserProfile.user_id)
        .join(User, User.id == UserProfile.user_id)
        .where(
            UserProfile.notify_searches.is_(True),
            User.bot_blocked.is_(False),
            User.is_banned.is_(False),
            User.last_active_at >= now - timedelta(days=21),
        )
        .order_by(User.last_active_at.desc())
        .limit(limit + len(exclude))
    )
    return [r[0] for r in rows if r[0] not in exclude][:limit]


__all__ = [name for name in dir() if not name.startswith("_")]
_ = and_  # keep import for type checkers
