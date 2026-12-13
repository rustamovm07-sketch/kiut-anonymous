"""Anonymous chat: queue, matching (queue + v6 open search), several chats at once, ending and blocking.

Guarantees:
* a user is in the queue at most once (unique constraint + checks);
* two people never share two active chats, and nobody goes over their chat limit
  (free / Premium) - checked under the match lock (PostgreSQL: row locks);
* a queued user is handed to exactly one partner (row is deleted in the same
  transaction that creates the match);
* users who blocked each other are never matched;
* "Next" does not immediately re-match the same two people.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.base import utcnow
from app.database.models import (
    MATCH_ACTIVE,
    MATCH_ENDED,
    ORIGIN_DIRECT,
    ORIGIN_OPEN,
    ORIGIN_QUEUE,
    AnonymousMatch,
    ChatQueue,
    User,
)
from app.database.repositories import chat_repo, user_repo

logger = logging.getLogger(__name__)

# Serialises matching inside one process. For several bot processes use
# PostgreSQL (row locks in pick_candidate) - see docs/ARCHITECTURE.md.
_match_lock = asyncio.Lock()
# After "Next" the skipped person is not offered again for this long.
REMATCH_AFTER_NEXT = timedelta(minutes=2)
DEFAULT_FREE_CHATS = 5
DEFAULT_PREMIUM_CHATS = 20


class SearchStatus(StrEnum):
    MATCHED = "matched"
    QUEUED = "queued"
    ALREADY_QUEUED = "already_queued"
    CHAT_LIMIT = "chat_limit"


class EndReason(StrEnum):
    STOP = "stop"
    NEXT = "next"
    BLOCK = "block"
    REPORT = "report"
    PARTNER_UNREACHABLE = "partner_unreachable"
    BANNED = "banned"
    DELETED = "deleted"
    LEFT = "left"  # Mini App closed and did not come back in time
    RESTART = "restart"
    IDLE = "idle"  # v6: no messages for CHAT_IDLE_HOURS


@dataclass(slots=True)
class SearchResult:
    status: SearchStatus
    match: AnonymousMatch | None = None
    partner: User | None = None


@dataclass(slots=True)
class EndResult:
    match: AnonymousMatch
    partner: User | None


def chat_limit(settings, user: User) -> int:
    """How many chats a user may have open at once."""
    if settings is None:
        return DEFAULT_PREMIUM_CHATS if user.has_premium() else DEFAULT_FREE_CHATS
    from app.core import plans

    return plans.of(settings, user).active_chats  # v17: per tier (VIP: no limit)


async def _create_match(session: AsyncSession, a: User, b: User, now: datetime, origin: str) -> AnonymousMatch:
    match = AnonymousMatch(user_a_id=a.id, user_b_id=b.id, started_at=now, origin=origin)
    session.add(match)
    a.chats_count += 1
    b.chats_count += 1
    return match


async def search(
    session: AsyncSession,
    user: User,
    unavailable_ids: set[int] | None = None,
    prefer_language: str | None = None,
    rank=None,
    settings=None,
) -> SearchResult:
    """Match user with the best compatible waiting user or queue them.

    unavailable_ids: queued users that must not be picked right now.
    prefer_language: Premium "same language" - try a partner speaking it first, then anyone.
    rank: async (session, entries) -> ordered user ids (smart matching in the hub).
    """
    async with _match_lock:
        if await chat_repo.count_active(session, user.id) >= chat_limit(settings, user):
            return SearchResult(SearchStatus.CHAT_LIMIT)
        if await chat_repo.get_queue_entry(session, user.id) is not None:
            return SearchResult(SearchStatus.ALREADY_QUEUED)

        exclude: set[int] = set(unavailable_ids or ())
        now = utcnow()
        previous = None
        last = await chat_repo.get_last_match(session, user.id)
        if last is not None:
            previous = last.partner_of(user.id)
        recently_skipped = (
            last is not None
            and last.end_reason == EndReason.NEXT.value
            and (last.ended_at is None or now - last.ended_at < REMATCH_AFTER_NEXT)
        )
        if previous is not None and (rank is None or recently_skipped):
            exclude.add(previous)

        entries = await chat_repo.list_candidates(session, user.id, exclude, now)
        if entries:
            # People already at their own chat limit are not offered.
            users = {u.id: u for u in (await session.execute(
                select(User).where(User.id.in_([e.user_id for e in entries]))
            )).scalars()}
            counts = await chat_repo.active_counts(session, list(users))
            entries = [e for e in entries if e.user_id in users
                       and counts.get(e.user_id, 0) < chat_limit(settings, users[e.user_id])]
        if rank is not None:
            # Smart matching: the caller orders all compatible waiting people
            # (filters both ways, online first, common interests, Premium priority).
            # The previous partner is not shut out (with few people online that would
            # leave both waiting forever) - they just come last.
            ordered = await rank(session, entries) if entries else []
            if previous in ordered and len(ordered) > 1:
                ordered.remove(previous)
                ordered.append(previous)
        else:
            ordered = [e.user_id for e in entries]
            if prefer_language:
                langs = {u.id: u.language for u in (await session.execute(
                    select(User).where(User.id.in_(ordered))
                )).scalars()} if ordered else {}
                ordered.sort(key=lambda uid: langs.get(uid) != prefer_language)
        if not ordered:
            return await _enqueue(session, user)

        partner_id = ordered[0]
        if not await chat_repo.remove_from_queue(session, partner_id):
            await _rollback(session, user)
            return await _enqueue(session, user)
        partner = await user_repo.get_by_id(session, partner_id)
        assert partner is not None
        match = await _create_match(session, partner, user, now, ORIGIN_QUEUE)
        try:
            await session.commit()
        except IntegrityError:
            await _rollback(session, user)
            logger.warning("match conflict for user id=%s, queueing instead", user.id)
            return await _enqueue(session, user)
        logger.info("match id=%s created", match.id)
        return SearchResult(SearchStatus.MATCHED, match=match, partner=partner)


async def start_open(session: AsyncSession, user: User, candidate_ids: list[int], settings=None) -> SearchResult:
    """v6 open search: start a chat with the first of `candidate_ids` (people who are not
    searching) that is still free to chat. Removes the searcher from the queue."""
    async with _match_lock:
        if await chat_repo.count_active(session, user.id) >= chat_limit(settings, user):
            return SearchResult(SearchStatus.CHAT_LIMIT)
        now = utcnow()
        for partner_id in candidate_ids:
            partner = await user_repo.get_by_id(session, partner_id)
            if partner is None or partner.id == user.id or partner.is_banned_now(now) or partner.bot_blocked:
                continue
            if await chat_repo.is_blocked_between(session, user.id, partner.id):
                continue
            if await chat_repo.get_active_match_between(session, user.id, partner.id) is not None:
                continue
            if await chat_repo.count_active(session, partner.id) >= chat_limit(settings, partner):
                continue
            await chat_repo.remove_from_queue(session, user.id)
            match = await _create_match(session, user, partner, now, ORIGIN_OPEN)
            try:
                await session.commit()
            except IntegrityError:
                await _rollback(session, user)
                continue
            logger.info("open match id=%s created", match.id)
            return SearchResult(SearchStatus.MATCHED, match=match, partner=partner)
        return SearchResult(SearchStatus.QUEUED)


class DirectStatus(StrEnum):
    MATCHED = "matched"
    EXISTING = "existing"  # they already have a chat together: open that one
    YOU_BUSY = "you_busy"  # the user is at their chat limit
    PARTNER_BUSY = "partner_busy"
    UNAVAILABLE = "unavailable"


async def start_direct(
    session: AsyncSession, user: User, partner: User, settings=None
) -> tuple[DirectStatus, AnonymousMatch | None]:
    """Open a chat between two specific users (invite, friend, mutual dating match)."""
    async with _match_lock:
        now = utcnow()
        if partner.is_banned_now(now) or partner.bot_blocked or partner.id == user.id:
            return DirectStatus.UNAVAILABLE, None
        if await chat_repo.is_blocked_between(session, user.id, partner.id):
            return DirectStatus.UNAVAILABLE, None
        existing = await chat_repo.get_active_match_between(session, user.id, partner.id)
        if existing is not None:
            return DirectStatus.EXISTING, existing
        if await chat_repo.count_active(session, user.id) >= chat_limit(settings, user):
            return DirectStatus.YOU_BUSY, None
        if await chat_repo.count_active(session, partner.id) >= chat_limit(settings, partner):
            return DirectStatus.PARTNER_BUSY, None
        match = await _create_match(session, user, partner, now, ORIGIN_DIRECT)
        try:
            await session.commit()
        except IntegrityError:
            await _rollback(session, user)
            return DirectStatus.PARTNER_BUSY, None
        logger.info("direct match id=%s created", match.id)
        return DirectStatus.MATCHED, match


async def start_staff(session: AsyncSession, staff: User, target: User) -> AnonymousMatch | None:
    """v17: a staff member opens a chat with anyone (no chat limits; blocks do not apply to the
    administration). An open staff chat between the two is reused; None when they already share
    an ordinary chat (staff never write as a stranger there)."""
    from app.database.models import ORIGIN_STAFF

    async with _match_lock:
        if target.id == staff.id or not target.is_registered:
            return None
        existing = await chat_repo.get_active_match_between(session, staff.id, target.id)
        if existing is not None:
            return existing if existing.origin == ORIGIN_STAFF else None
        match = AnonymousMatch(user_a_id=staff.id, user_b_id=target.id, started_at=utcnow(), origin=ORIGIN_STAFF)
        session.add(match)
        try:
            await session.commit()
        except IntegrityError:
            await session.rollback()
            return None
        logger.info("staff match id=%s created", match.id)
        return match


async def _rollback(session: AsyncSession, user: User) -> None:
    # rollback() expires loaded objects; reload so callers can keep using them
    # (lazy loading is not possible with AsyncSession).
    await session.rollback()
    await session.refresh(user)


async def _enqueue(session: AsyncSession, user: User) -> SearchResult:
    session.add(ChatQueue(user_id=user.id))
    try:
        await session.commit()
    except IntegrityError:
        await _rollback(session, user)
        return SearchResult(SearchStatus.ALREADY_QUEUED)
    return SearchResult(SearchStatus.QUEUED)


async def cancel_search(session: AsyncSession, user: User) -> bool:
    removed = await chat_repo.remove_from_queue(session, user.id)
    await session.commit()
    return removed


async def _finish(session: AsyncSession, match: AnonymousMatch, user_id: int | None, reason: EndReason) -> None:
    match.status = MATCH_ENDED
    match.ended_at = utcnow()
    match.ended_by_id = user_id
    match.end_reason = reason.value


async def end_match(session: AsyncSession, match_id: int, user_id: int, reason: EndReason) -> EndResult | None:
    """End one active chat of `user_id`."""
    match = await session.get(AnonymousMatch, match_id)
    if match is None or match.status != MATCH_ACTIVE or not match.has_participant(user_id):
        return None
    await _finish(session, match, user_id, reason)
    partner_id = match.partner_of(user_id)
    await session.commit()
    partner = await user_repo.get_by_id(session, partner_id) if partner_id else None
    logger.info("match id=%s ended reason=%s", match.id, reason.value)
    return EndResult(match=match, partner=partner)


async def end_all_matches(session: AsyncSession, user_id: int, reason: EndReason) -> list[EndResult]:
    """End every active chat of `user_id` (ban, account deletion)."""
    matches = await chat_repo.get_active_matches(session, user_id)
    for match in matches:
        await _finish(session, match, user_id, reason)
    await session.commit()
    results = []
    for match in matches:
        partner_id = match.partner_of(user_id)
        partner = await user_repo.get_by_id(session, partner_id) if partner_id else None
        results.append(EndResult(match=match, partner=partner))
    if matches:
        logger.info("user id=%s: %s chats ended reason=%s", user_id, len(matches), reason.value)
    return results


async def end_active_match(session: AsyncSession, user_id: int, reason: EndReason) -> EndResult | None:
    """End the user's most recent active chat (kept for callers that think in one chat)."""
    match = await chat_repo.get_active_match(session, user_id)
    if match is None:
        return None
    return await end_match(session, match.id, user_id, reason)


async def expire_idle_matches(session: AsyncSession, idle_for: timedelta) -> list[AnonymousMatch]:
    """End chats without a message for `idle_for`. Returns them (both people get told)."""
    from app.core import plans
    from app.core.config import get_settings
    from app.services.chat_history_service import paid_users

    settings = get_settings()
    forever = [code for code in plans.TIERS if plans.perks(settings, code).idle_forever]  # VIP, VIP+
    matches = await chat_repo.list_idle_matches(session, utcnow() - idle_for,
                                                keep_users=paid_users(forever, utcnow()) if forever else None)
    for match in matches:
        await _finish(session, match, None, EndReason.IDLE)
    await session.commit()
    if matches:
        logger.info("%s idle chats ended", len(matches))
    return matches


async def register_message(session: AsyncSession, match_id: int, sender_id: int) -> None:
    await chat_repo.increment_message_counters(session, match_id, sender_id, utcnow())
    await session.commit()


async def get_match_for_participant(
    session: AsyncSession, match_id: int, user_id: int
) -> AnonymousMatch | None:
    match = await session.get(AnonymousMatch, match_id)
    if match is None or not match.has_participant(user_id):
        return None
    return match


async def block_partner(session: AsyncSession, user: User, match: AnonymousMatch) -> bool:
    """Block the other participant of `match`. Returns False if already blocked."""
    partner_id = match.partner_of(user.id)
    if partner_id is None:
        return False
    created = await chat_repo.add_block(session, user.id, partner_id, match.id)
    await session.commit()
    return created


async def expire_old_searches(session: AsyncSession, timeout: timedelta) -> list[User]:
    """Remove users waiting longer than `timeout`. Returns them for notification."""
    async with _match_lock:
        threshold: datetime = utcnow() - timeout
        entries = await chat_repo.list_expired_queue(session, threshold)
        users: list[User] = []
        for entry in entries:
            if await chat_repo.remove_from_queue(session, entry.user_id):
                user = await user_repo.get_by_id(session, entry.user_id)
                if user is not None:
                    users.append(user)
        await session.commit()
        return users


async def reset_live_state(session: AsyncSession) -> int:
    """On startup nobody is connected yet: clear the queue. v6: chats survive a restart
    (they are conversations now); idle ones end through expire_idle_matches."""
    from sqlalchemy import delete

    result = await session.execute(delete(ChatQueue))
    await session.commit()
    return result.rowcount or 0


__all__ = [name for name in dir() if not name.startswith("_")]
_ = MATCH_ACTIVE
