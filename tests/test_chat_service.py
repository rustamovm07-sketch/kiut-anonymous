import asyncio
from datetime import timedelta

from sqlalchemy import func, select

from app.database.base import utcnow
from app.database.models import MATCH_ACTIVE, AnonymousMatch, ChatQueue
from app.database.repositories import chat_repo
from app.services import chat_service
from app.services.chat_service import EndReason, SearchStatus
from tests.conftest import make_user


async def _queue_size(session) -> int:
    return int(await session.scalar(select(func.count(ChatQueue.id))))


async def test_two_users_get_matched(session):
    a = await make_user(session)
    b = await make_user(session)

    first = await chat_service.search(session, a)
    assert first.status is SearchStatus.QUEUED

    second = await chat_service.search(session, b)
    assert second.status is SearchStatus.MATCHED
    assert second.partner.id == a.id
    assert await _queue_size(session) == 0
    assert (await chat_repo.get_active_match(session, a.id)).id == second.match.id
    assert a.chats_count == 1 and b.chats_count == 1


async def test_no_duplicate_queue_entries(session):
    a = await make_user(session)
    assert (await chat_service.search(session, a)).status is SearchStatus.QUEUED
    assert (await chat_service.search(session, a)).status is SearchStatus.ALREADY_QUEUED
    assert await _queue_size(session) == 1


async def test_user_in_chat_can_search_for_another_chat(session):
    """v6: several chats at once - a person in a chat can look for one more partner."""
    a = await make_user(session)
    b = await make_user(session)
    await chat_service.search(session, a)
    await chat_service.search(session, b)
    assert (await chat_service.search(session, a)).status is SearchStatus.QUEUED
    # b is already chatting with a: never matched with a twice
    assert (await chat_service.search(session, b)).status is SearchStatus.QUEUED
    c = await make_user(session)
    result = await chat_service.search(session, c)
    assert result.status is SearchStatus.MATCHED
    assert await chat_repo.count_active(session, a.id) + await chat_repo.count_active(session, b.id) == 3


async def test_chat_limit(session):
    from app.core.config import Settings

    # v17: limits come from the plans (app/core/plans.py), which read more settings than these two
    settings = Settings(bot_token="123456:TEST-TOKEN", free_active_chats=1, premium_active_chats=3)
    a = await make_user(session)
    b = await make_user(session)
    await chat_service.search(session, a, settings=settings)
    assert (await chat_service.search(session, b, settings=settings)).status is SearchStatus.MATCHED
    assert (await chat_service.search(session, a, settings=settings)).status is SearchStatus.CHAT_LIMIT
    # a Premium user may have more
    a.is_premium = True
    a.premium_until = utcnow() + timedelta(days=3)
    await session.commit()
    assert (await chat_service.search(session, a, settings=settings)).status is SearchStatus.QUEUED
    await chat_repo.remove_from_queue(session, a.id)
    await session.commit()
    # someone who reached their limit while waiting is not picked from the queue
    d = await make_user(session)
    assert (await chat_service.search(session, d, settings=settings)).status is SearchStatus.QUEUED
    x = await make_user(session)
    assert (await chat_service.start_open(session, x, [d.id], settings)).status is SearchStatus.MATCHED
    e = await make_user(session)
    assert (await chat_service.search(session, e, settings=settings)).status is SearchStatus.QUEUED


async def test_open_chat_with_someone_not_searching(session):
    a = await make_user(session)
    idle = await make_user(session)
    result = await chat_service.start_open(session, a, [idle.id])
    assert result.status is SearchStatus.MATCHED
    assert result.partner.id == idle.id
    assert result.match.origin == "open"
    # the same pair is not opened twice
    again = await chat_service.start_open(session, a, [idle.id])
    assert again.status is not SearchStatus.MATCHED


async def test_end_one_chat_keeps_the_others(session):
    a = await make_user(session)
    b = await make_user(session)
    c = await make_user(session)
    m1 = (await chat_service.start_open(session, a, [b.id])).match
    m2 = (await chat_service.start_open(session, a, [c.id])).match
    ended = await chat_service.end_match(session, m1.id, a.id, EndReason.STOP)
    assert ended.partner.id == b.id
    active = await chat_repo.get_active_matches(session, a.id)
    assert [m.id for m in active] == [m2.id]
    assert await chat_service.end_match(session, m1.id, a.id, EndReason.STOP) is None


async def test_idle_chats_expire(session):
    a = await make_user(session)
    b = await make_user(session)
    c = await make_user(session)
    old = (await chat_service.start_open(session, a, [b.id])).match
    fresh = (await chat_service.start_open(session, a, [c.id])).match
    old.started_at = utcnow() - timedelta(hours=30)
    old.last_message_at = utcnow() - timedelta(hours=26)
    await session.commit()
    expired = await chat_service.expire_idle_matches(session, timedelta(hours=24))
    assert [m.id for m in expired] == [old.id]
    assert old.end_reason == "idle"
    assert [m.id for m in await chat_repo.get_active_matches(session, a.id)] == [fresh.id]


async def test_blocked_users_are_not_matched(session):
    a = await make_user(session)
    b = await make_user(session)
    await chat_repo.add_block(session, a.id, b.id, None)
    await session.commit()

    await chat_service.search(session, a)
    assert (await chat_service.search(session, b)).status is SearchStatus.QUEUED  # not matched
    c = await make_user(session)
    result = await chat_service.search(session, c)
    assert result.status is SearchStatus.MATCHED
    assert result.partner.id == a.id  # oldest compatible user


async def test_next_does_not_rematch_same_partner(session):
    a = await make_user(session)
    b = await make_user(session)
    await chat_service.search(session, a)
    await chat_service.search(session, b)

    await chat_service.end_active_match(session, a.id, EndReason.NEXT)
    await chat_service.search(session, a)  # a waits
    assert (await chat_service.search(session, b)).status is SearchStatus.QUEUED  # not a again

    c = await make_user(session)
    result = await chat_service.search(session, c)
    assert result.status is SearchStatus.MATCHED
    assert result.partner.id == a.id


async def test_banned_and_unreachable_users_are_skipped(session):
    banned = await make_user(session)
    unreachable = await make_user(session)
    expired_ban = await make_user(session)
    seeker = await make_user(session)

    for u in (banned, unreachable, expired_ban):
        session.add(ChatQueue(user_id=u.id))
    banned.is_banned = True
    unreachable.bot_blocked = True
    expired_ban.is_banned = True
    expired_ban.ban_until = utcnow() - timedelta(hours=1)
    await session.commit()

    result = await chat_service.search(session, seeker)
    assert result.status is SearchStatus.MATCHED
    assert result.partner.id == expired_ban.id


async def test_end_match(session):
    a = await make_user(session)
    b = await make_user(session)
    await chat_service.search(session, a)
    await chat_service.search(session, b)

    ended = await chat_service.end_active_match(session, b.id, EndReason.STOP)
    assert ended.partner.id == a.id
    assert ended.match.status != MATCH_ACTIVE
    assert ended.match.end_reason == "stop"
    assert await chat_service.end_active_match(session, a.id, EndReason.STOP) is None
    # both can chat again
    assert (await chat_service.search(session, a)).status is SearchStatus.QUEUED


async def test_concurrent_searches_never_double_match(session_factory):
    async with session_factory() as s:
        users = [await make_user(s) for _ in range(20)]
    ids = [u.id for u in users]

    async def search(user_id):
        async with session_factory() as s:
            user = await s.get(type(users[0]), user_id)
            return await chat_service.search(s, user)

    results = await asyncio.gather(*(search(i) for i in ids))
    matched = [r for r in results if r.status is SearchStatus.MATCHED]
    queued = [r for r in results if r.status is SearchStatus.QUEUED]
    assert len(matched) == 10 and len(queued) == 10

    async with session_factory() as s:
        active = list((await s.execute(
            select(AnonymousMatch).where(AnonymousMatch.status == MATCH_ACTIVE)
        )).scalars())
        participants = [m.user_a_id for m in active] + [m.user_b_id for m in active]
        assert len(active) == 10
        assert sorted(participants) == sorted(ids)  # everyone exactly once
        assert await _queue_size(s) == 0


async def test_expire_old_searches(session):
    a = await make_user(session)
    session.add(ChatQueue(user_id=a.id, created_at=utcnow() - timedelta(minutes=30)))
    b = await make_user(session)
    session.add(ChatQueue(user_id=b.id))
    await session.commit()

    expired = await chat_service.expire_old_searches(session, timedelta(minutes=15))
    assert [u.id for u in expired] == [a.id]
    assert await _queue_size(session) == 1
