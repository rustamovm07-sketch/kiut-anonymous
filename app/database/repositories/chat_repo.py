from __future__ import annotations

from datetime import datetime

from sqlalchemy import and_, delete, exists, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import (
    MATCH_ACTIVE,
    AnonymousMatch,
    BlockedUser,
    ChatQueue,
    User,
    UserProfile,
)


def _involves(user_id: int):
    return or_(AnonymousMatch.user_a_id == user_id, AnonymousMatch.user_b_id == user_id)


async def get_active_matches(session: AsyncSession, user_id: int) -> list[AnonymousMatch]:
    """Every chat the user is in right now (v6: several at once), oldest first."""
    result = await session.execute(
        select(AnonymousMatch)
        .where(AnonymousMatch.status == MATCH_ACTIVE, _involves(user_id))
        .order_by(AnonymousMatch.started_at, AnonymousMatch.id)
    )
    return list(result.scalars())


async def get_active_match(session: AsyncSession, user_id: int) -> AnonymousMatch | None:
    """The user's most recent active chat (or None)."""
    result = await session.execute(
        select(AnonymousMatch)
        .where(AnonymousMatch.status == MATCH_ACTIVE, _involves(user_id))
        .order_by(AnonymousMatch.started_at.desc(), AnonymousMatch.id.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


async def get_active_match_between(session: AsyncSession, a: int, b: int) -> AnonymousMatch | None:
    result = await session.execute(
        select(AnonymousMatch).where(
            AnonymousMatch.status == MATCH_ACTIVE,
            or_(
                and_(AnonymousMatch.user_a_id == a, AnonymousMatch.user_b_id == b),
                and_(AnonymousMatch.user_a_id == b, AnonymousMatch.user_b_id == a),
            ),
        ).limit(1)
    )
    return result.scalar_one_or_none()


async def count_active(session: AsyncSession, user_id: int) -> int:
    return int(await session.scalar(
        select(func.count(AnonymousMatch.id)).where(AnonymousMatch.status == MATCH_ACTIVE, _involves(user_id))
    ) or 0)


async def active_counts(session: AsyncSession, user_ids: list[int]) -> dict[int, int]:
    """user id -> number of active chats, for many users in two queries."""
    if not user_ids:
        return {}
    counts = dict.fromkeys(user_ids, 0)
    for column in (AnonymousMatch.user_a_id, AnonymousMatch.user_b_id):
        rows = await session.execute(
            select(column, func.count(AnonymousMatch.id))
            .where(AnonymousMatch.status == MATCH_ACTIVE, column.in_(user_ids))
            .group_by(column)
        )
        for uid, n in rows:
            counts[uid] = counts.get(uid, 0) + int(n)
    return counts


async def get_last_match(session: AsyncSession, user_id: int) -> AnonymousMatch | None:
    result = await session.execute(
        select(AnonymousMatch)
        .where(_involves(user_id))
        .order_by(AnonymousMatch.started_at.desc(), AnonymousMatch.id.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


async def get_queue_entry(session: AsyncSession, user_id: int) -> ChatQueue | None:
    result = await session.execute(select(ChatQueue).where(ChatQueue.user_id == user_id))
    return result.scalar_one_or_none()


async def remove_from_queue(session: AsyncSession, user_id: int) -> bool:
    result = await session.execute(delete(ChatQueue).where(ChatQueue.user_id == user_id))
    return result.rowcount > 0


def _blocked_between(a, b):
    """SQL condition: a blocked b or b blocked a."""
    return exists().where(
        or_(
            and_(BlockedUser.blocker_id == a, BlockedUser.blocked_id == b),
            and_(BlockedUser.blocker_id == b, BlockedUser.blocked_id == a),
        )
    )


def _chatting_with(user_col, user_id: int):
    """SQL condition: `user_col` already has an active chat with `user_id`."""
    return exists().where(
        AnonymousMatch.status == MATCH_ACTIVE,
        or_(
            and_(AnonymousMatch.user_a_id == user_col, AnonymousMatch.user_b_id == user_id),
            and_(AnonymousMatch.user_a_id == user_id, AnonymousMatch.user_b_id == user_col),
        ),
    )


def _not_banned(now: datetime):
    return or_(User.is_banned.is_(False), and_(User.ban_until.is_not(None), User.ban_until <= now))


async def pick_candidate(
    session: AsyncSession,
    user_id: int,
    exclude_ids: set[int],
    now: datetime,
    language: str | None = None,
) -> ChatQueue | None:
    """Oldest waiting user that can be matched with `user_id` (optionally only one speaking `language`).

    On PostgreSQL the row is locked (FOR UPDATE SKIP LOCKED) so that two bot
    workers never take the same candidate. SQLite ignores the clause; there a
    process-wide lock in the service serialises matching.
    """
    stmt = (
        select(ChatQueue)
        .join(User, User.id == ChatQueue.user_id)
        .where(
            ChatQueue.user_id != user_id,
            _not_banned(now),
            User.bot_blocked.is_(False),
            ~_blocked_between(ChatQueue.user_id, user_id),
            ~_chatting_with(ChatQueue.user_id, user_id),
        )
        .order_by(ChatQueue.created_at, ChatQueue.id)
        .limit(1)
        .with_for_update(skip_locked=True, of=ChatQueue)
    )
    if exclude_ids:
        stmt = stmt.where(ChatQueue.user_id.not_in(exclude_ids))
    if language:
        stmt = stmt.where(User.language == language)
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def list_candidates(
    session: AsyncSession,
    user_id: int,
    exclude_ids: set[int],
    now: datetime,
    limit: int = 50,
) -> list[ChatQueue]:
    """Every waiting user that can be matched with `user_id`, oldest first (for ranking)."""
    stmt = (
        select(ChatQueue)
        .join(User, User.id == ChatQueue.user_id)
        .where(
            ChatQueue.user_id != user_id,
            _not_banned(now),
            User.bot_blocked.is_(False),
            ~_blocked_between(ChatQueue.user_id, user_id),
            ~_chatting_with(ChatQueue.user_id, user_id),
        )
        .order_by(ChatQueue.created_at, ChatQueue.id)
        .limit(limit)
    )
    if exclude_ids:
        stmt = stmt.where(ChatQueue.user_id.not_in(exclude_ids))
    return list((await session.execute(stmt)).scalars())


async def list_open_candidates(
    session: AsyncSession,
    user_id: int,
    exclude_ids: set[int],
    now: datetime,
    active_since: datetime,
    limit: int = 200,
    only_ids: set[int] | None = None,
) -> list[User]:
    """v6 open search: people who joined the bot but are not searching right now.

    ``only_ids`` narrows the list to these users (v7: the people online right now).

    Registered, reachable, not banned, recently active, not blocked either way, not already
    chatting with the searcher, and who did not switch "open chats" off. Most recent first."""
    stmt = (
        select(User)
        .outerjoin(UserProfile, UserProfile.user_id == User.id)
        .where(
            User.id != user_id,
            User.terms_accepted_at.is_not(None),
            User.language.is_not(None),
            _not_banned(now),
            User.bot_blocked.is_(False),
            User.last_active_at >= active_since,
            or_(UserProfile.user_id.is_(None), UserProfile.open_chats.is_(True)),
            ~exists().where(ChatQueue.user_id == User.id),
            ~_blocked_between(User.id, user_id),
            ~_chatting_with(User.id, user_id),
        )
        .order_by(User.last_active_at.desc(), User.id.desc())
        .limit(limit)
    )
    if exclude_ids:
        stmt = stmt.where(User.id.not_in(exclude_ids))
    if only_ids is not None:
        if not only_ids:
            return []
        stmt = stmt.where(User.id.in_(only_ids))
    return list((await session.execute(stmt)).scalars())


async def list_expired_queue(session: AsyncSession, older_than: datetime) -> list[ChatQueue]:
    result = await session.execute(select(ChatQueue).where(ChatQueue.created_at < older_than))
    return list(result.scalars())


async def list_idle_matches(session: AsyncSession, idle_before: datetime, limit: int = 500,
                            keep_users=None) -> list[AnonymousMatch]:
    """Active chats without a message since `idle_before` (or never, and started before it).
    v17: chats of `keep_users` (VIP: a select of user ids) and staff chats never go idle."""
    from app.database.models import ORIGIN_STAFF

    conds = [
        AnonymousMatch.status == MATCH_ACTIVE,
        func.coalesce(AnonymousMatch.last_message_at, AnonymousMatch.started_at) < idle_before,
        AnonymousMatch.origin != ORIGIN_STAFF,
    ]
    if keep_users is not None:
        conds += [AnonymousMatch.user_a_id.not_in(keep_users), AnonymousMatch.user_b_id.not_in(keep_users)]
    result = await session.execute(select(AnonymousMatch).where(*conds).limit(limit))
    return list(result.scalars())


async def is_blocked_between(session: AsyncSession, a: int, b: int) -> bool:
    return bool(await session.scalar(select(_blocked_between(a, b))))


async def add_block(
    session: AsyncSession, blocker_id: int, blocked_id: int, match_id: int | None
) -> bool:
    """Returns False if the block already existed."""
    existing = await session.execute(
        select(BlockedUser.id).where(
            BlockedUser.blocker_id == blocker_id, BlockedUser.blocked_id == blocked_id
        )
    )
    if existing.first() is not None:
        return False
    session.add(BlockedUser(blocker_id=blocker_id, blocked_id=blocked_id, match_id=match_id))
    return True


async def increment_message_counters(session: AsyncSession, match_id: int, sender_id: int, now: datetime) -> None:
    await session.execute(
        update(AnonymousMatch)
        .where(AnonymousMatch.id == match_id)
        .values(messages_count=AnonymousMatch.messages_count + 1, last_message_at=now)
    )
    await session.execute(
        update(User).where(User.id == sender_id).values(messages_sent=User.messages_sent + 1)
    )
