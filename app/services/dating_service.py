"""Anonymous dating (18+): profiles, like / pass, mutual matches.

Privacy: other users see only the nickname, age, faculty, interests and bio
the user wrote. The public identifier is DatingProfile.id, never users.id
or the Telegram id. Chat with a match goes through the anonymous chat hub.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from sqlalchemy import and_, case, delete, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.core import kiut
from app.core.text import clean_text, contains_link
from app.database.base import utcnow
from app.database.models import (
    DATING_MAX_AGE,
    DATING_MIN_AGE,
    BlockedUser,
    DatingLike,
    DatingProfile,
    User,
)
from app.database.repositories import chat_repo
from app.services.errors import ServiceError

logger = logging.getLogger(__name__)

# v9: the KIUT programmes (ISE, BMA, BAN ...); old broad areas stay valid (app.core.kiut).
FACULTIES = kiut.FACULTY_CHOICES
NICK_MIN, NICK_MAX = 2, 32
INTERESTS_MAX = 200
BIO_MAX = 300


def _not_banned(now):
    return or_(User.is_banned.is_(False), and_(User.ban_until.is_not(None), User.ban_until <= now))


async def get_profile(session: AsyncSession, user_id: int) -> DatingProfile | None:
    return await session.scalar(select(DatingProfile).where(DatingProfile.user_id == user_id))


async def save_profile(session: AsyncSession, user: User, data: dict) -> DatingProfile:
    if data.get("confirm_18") is not True:
        raise ServiceError("age_confirm")
    nickname = clean_text(data.get("nickname"), NICK_MAX)
    if not NICK_MIN <= len(nickname) <= NICK_MAX or "\n" in nickname:
        raise ServiceError("nickname")
    age = data.get("age")
    if not isinstance(age, int) or isinstance(age, bool) or not DATING_MIN_AGE <= age <= DATING_MAX_AGE:
        raise ServiceError("age")
    faculty = data.get("faculty") or None
    if faculty is not None and not kiut.is_valid_faculty(faculty):
        raise ServiceError("invalid")
    interests = clean_text(data.get("interests", ""), INTERESTS_MAX)
    bio = clean_text(data.get("bio", ""), BIO_MAX)
    if len(interests) > INTERESTS_MAX or len(bio) > BIO_MAX:
        raise ServiceError("too_long")
    for text in (nickname, interests, bio):
        if contains_link(text):
            raise ServiceError("links_blocked")

    profile = await get_profile(session, user.id)
    if profile is None:
        profile = DatingProfile(user_id=user.id, age_confirmed_at=utcnow())
        session.add(profile)
    profile.nickname = nickname
    profile.age = age
    profile.faculty = faculty
    profile.interests = interests
    profile.bio = bio
    try:
        await session.commit()
    except IntegrityError:  # created concurrently from a second device
        await session.rollback()
        raise ServiceError("conflict", 409)
    return profile


async def set_hidden(session: AsyncSession, user: User, hidden: bool) -> DatingProfile:
    profile = await get_profile(session, user.id)
    if profile is None:
        raise ServiceError("no_profile", 404)
    profile.is_hidden = hidden
    await session.commit()
    return profile


async def delete_profile(session: AsyncSession, user: User) -> None:
    await session.execute(delete(DatingProfile).where(DatingProfile.user_id == user.id))
    await session.execute(
        delete(DatingLike).where(or_(DatingLike.from_id == user.id, DatingLike.to_id == user.id))
    )
    await session.commit()


def _blocked_either(me: int, other_col):
    return (
        select(BlockedUser.id)
        .where(
            or_(
                and_(BlockedUser.blocker_id == me, BlockedUser.blocked_id == other_col),
                and_(BlockedUser.blocker_id == other_col, BlockedUser.blocked_id == me),
            )
        )
        .exists()
    )


async def candidates(
    session: AsyncSession,
    user: User,
    limit: int = 10,
    min_age: int | None = None,
    max_age: int | None = None,
    faculty: str | None = None,
) -> list[DatingProfile]:
    """Visible profiles the user has not rated yet: Premium members first (boost), then random."""
    now = utcnow()
    rated = select(DatingLike.id).where(DatingLike.from_id == user.id, DatingLike.to_id == DatingProfile.user_id).exists()
    stmt = (
        select(DatingProfile)
        .join(User, User.id == DatingProfile.user_id)
        .where(
            DatingProfile.user_id != user.id,
            DatingProfile.is_hidden.is_(False),
            _not_banned(now),
            ~rated,
            ~_blocked_either(user.id, DatingProfile.user_id),
        )
        .order_by(_premium_first(now), func.random())
        .limit(min(limit, 20))
    )
    if min_age is not None:
        stmt = stmt.where(DatingProfile.age >= min_age)
    if max_age is not None:
        stmt = stmt.where(DatingProfile.age <= max_age)
    if faculty:
        stmt = stmt.where(DatingProfile.faculty == faculty)
    return list((await session.execute(stmt)).scalars())


def _premium_first(now):
    active = and_(User.is_premium.is_(True), or_(User.premium_until.is_(None), User.premium_until > now))
    return case((active, 0), else_=1)


async def _profile_by_public_id(session: AsyncSession, profile_id: int) -> DatingProfile:
    profile = await session.get(DatingProfile, profile_id)
    if profile is None:
        raise ServiceError("not_found", 404)
    return profile


@dataclass(slots=True)
class RateResult:
    mutual: bool
    target: DatingProfile
    me: DatingProfile


async def rate(session: AsyncSession, user: User, profile_id: int, liked: bool) -> RateResult:
    me = await get_profile(session, user.id)
    if me is None:
        raise ServiceError("no_profile", 409)
    if me.is_hidden:
        raise ServiceError("profile_hidden", 409)
    target = await _profile_by_public_id(session, profile_id)
    if target.user_id == user.id or target.is_hidden:
        raise ServiceError("not_found", 404)
    if await chat_repo.is_blocked_between(session, user.id, target.user_id):
        raise ServiceError("not_found", 404)
    existing = await session.scalar(
        select(DatingLike).where(DatingLike.from_id == user.id, DatingLike.to_id == target.user_id)
    )
    if existing is not None:
        raise ServiceError("already_rated", 409)
    session.add(DatingLike(from_id=user.id, to_id=target.user_id, liked=liked))
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise ServiceError("already_rated", 409)
    mutual = False
    if liked:
        back = await session.scalar(
            select(DatingLike.id).where(
                DatingLike.from_id == target.user_id, DatingLike.to_id == user.id, DatingLike.liked.is_(True)
            )
        )
        mutual = back is not None
        if mutual:
            logger.info("dating match between profiles %s and %s", me.id, target.id)
    return RateResult(mutual, target, me)


async def matches(session: AsyncSession, user: User) -> list[DatingProfile]:
    """Profiles with a mutual like (and no block either way)."""
    mine = aliased(DatingLike)
    theirs = aliased(DatingLike)
    stmt = (
        select(DatingProfile)
        .join(mine, and_(mine.from_id == user.id, mine.to_id == DatingProfile.user_id, mine.liked.is_(True)))
        .join(theirs, and_(theirs.from_id == DatingProfile.user_id, theirs.to_id == user.id, theirs.liked.is_(True)))
        .where(~_blocked_either(user.id, DatingProfile.user_id))
        .order_by(mine.created_at.desc())
        .limit(100)
    )
    return list((await session.execute(stmt)).scalars())


async def likes_received(session: AsyncSession, user: User) -> list[DatingProfile]:
    """Premium: who liked me and is still waiting for my answer."""
    mine = aliased(DatingLike)
    answered = (
        select(mine.id)
        .where(mine.from_id == user.id, mine.to_id == DatingProfile.user_id)
        .correlate(DatingProfile)
        .exists()
    )
    stmt = (
        select(DatingProfile)
        .join(DatingLike, and_(DatingLike.from_id == DatingProfile.user_id, DatingLike.to_id == user.id))
        .where(
            DatingLike.liked.is_(True),
            DatingProfile.is_hidden.is_(False),
            ~answered,
            ~_blocked_either(user.id, DatingProfile.user_id),
        )
        .order_by(DatingLike.created_at.desc())
        .limit(50)
    )
    return list((await session.execute(stmt)).scalars())


async def count_likes_received(session: AsyncSession, user: User) -> int:
    mine = aliased(DatingLike)
    stmt = (
        select(func.count(DatingLike.id))
        .outerjoin(mine, and_(mine.from_id == user.id, mine.to_id == DatingLike.from_id))
        .where(DatingLike.to_id == user.id, DatingLike.liked.is_(True), mine.id.is_(None))
    )
    return int(await session.scalar(stmt) or 0)


async def get_match_profile(session: AsyncSession, user: User, profile_id: int) -> DatingProfile:
    """The profile must be a current mutual match of `user`."""
    target = await _profile_by_public_id(session, profile_id)
    for profile in await matches(session, user):
        if profile.id == target.id:
            return target
    raise ServiceError("not_match", 403)


async def unmatch(session: AsyncSession, user: User, profile_id: int) -> None:
    target = await get_match_profile(session, user, profile_id)
    like = await session.scalar(
        select(DatingLike).where(DatingLike.from_id == user.id, DatingLike.to_id == target.user_id)
    )
    if like is not None:
        like.liked = False
    await session.commit()


async def report(session: AsyncSession, user: User, profile_id: int, reason: str) -> tuple[str, "Report | None"]:
    """Report a profile; also blocks it. Returns (created | duplicate, report)."""
    from app.database.models import REPORT_REASONS, TARGET_PROFILE, Report

    if reason not in REPORT_REASONS:
        raise ServiceError("invalid")
    target = await _profile_by_public_id(session, profile_id)
    if target.user_id == user.id:
        raise ServiceError("own_content")
    duplicate = await session.scalar(
        select(Report.id).where(
            Report.reporter_id == user.id, Report.target_type == TARGET_PROFILE, Report.target_id == target.id
        )
    )
    await block(session, user, profile_id)
    if duplicate is not None:
        return "duplicate", None
    item = Report(
        reporter_id=user.id, reported_id=target.user_id, target_type=TARGET_PROFILE, target_id=target.id, reason=reason
    )
    session.add(item)
    await session.commit()
    return "created", item


async def block(session: AsyncSession, user: User, profile_id: int) -> None:
    target = await _profile_by_public_id(session, profile_id)
    if target.user_id == user.id:
        raise ServiceError("invalid")
    await chat_repo.add_block(session, user.id, target.user_id, None)
    like = await session.scalar(
        select(DatingLike).where(DatingLike.from_id == user.id, DatingLike.to_id == target.user_id)
    )
    if like is None:
        session.add(DatingLike(from_id=user.id, to_id=target.user_id, liked=False))
    else:
        like.liked = False
    await session.commit()
