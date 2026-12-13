from datetime import timedelta

from sqlalchemy import func, select

from app.database.models import AdminLog, AnonymousMatch, BlockedUser, ChatQueue, Report
from app.database.repositories import chat_repo, user_repo
from app.services import chat_service, moderation_service, user_service
from app.services.chat_service import EndReason
from app.services.moderation_service import ReportStatus
from tests.conftest import make_user


async def _pair(session):
    a = await make_user(session)
    b = await make_user(session)
    await chat_service.search(session, a)
    result = await chat_service.search(session, b)
    return a, b, result.match


async def test_report_creates_report_and_block(session):
    a, b, match = await _pair(session)
    await chat_service.end_active_match(session, a.id, EndReason.REPORT)

    outcome = await moderation_service.report_partner(session, a, match.id, "abuse", 5, 24)
    assert outcome.status is ReportStatus.CREATED
    assert outcome.reported.id == b.id
    assert await chat_repo.is_blocked_between(session, a.id, b.id)

    again = await moderation_service.report_partner(session, a, match.id, "spam", 5, 24)
    assert again.status is ReportStatus.DUPLICATE


async def test_report_rejects_outsiders_and_bad_reasons(session):
    a, b, match = await _pair(session)
    outsider = await make_user(session)
    assert (await moderation_service.report_partner(session, outsider, match.id, "spam", 5, 24)).status is ReportStatus.INVALID
    assert (await moderation_service.report_partner(session, a, match.id, "<script>", 5, 24)).status is ReportStatus.INVALID
    assert (await moderation_service.report_partner(session, a, 999999, "spam", 5, 24)).status is ReportStatus.INVALID


async def test_auto_ban_after_threshold(session):
    target = await make_user(session)
    for i in range(3):
        reporter = await make_user(session)
        await chat_service.search(session, target)
        result = await chat_service.search(session, reporter)
        assert result.partner.id == target.id
        await chat_service.end_active_match(session, reporter.id, EndReason.REPORT)
        outcome = await moderation_service.report_partner(session, reporter, result.match.id, "spam", 3, 24)
        assert outcome.auto_banned is (i == 2)

    await session.refresh(target)
    assert target.is_banned_now()
    assert target.ban_until is not None


async def test_ban_ends_chat_and_resolve_report(session):
    a, b, match = await _pair(session)
    outcome = await moderation_service.report_partner(session, a, match.id, "threat", 5, 24)

    result = await moderation_service.resolve_report(session, outcome.report.id, "perm", admin_telegram_id=42)
    report, ban = result
    assert report.status == "resolved"
    assert ban.user.id == b.id and ban.user.is_banned_now() and ban.user.ban_until is None
    assert await chat_repo.get_active_match(session, b.id) is None
    assert await moderation_service.resolve_report(session, report.id, "dismiss", 42) is None
    logs = await session.scalar(select(func.count(AdminLog.id)))
    assert logs >= 2

    await moderation_service.unban_user(session, b, 42)
    assert not b.is_banned_now()


async def test_temporary_ban(session):
    a = await make_user(session)
    await chat_service.search(session, a)
    await moderation_service.ban_user(session, a, timedelta(hours=1), "test", 42)
    assert a.is_banned_now()
    assert await chat_repo.get_queue_entry(session, a.id) is None


async def test_stats(session):
    await _pair(session)
    waiting = await make_user(session)
    await chat_service.search(session, waiting)
    stats = await moderation_service.get_stats(session)
    assert stats.total_users == 3
    assert stats.active_chats == 1
    assert stats.in_queue == 1


async def test_get_or_create_and_referral(session):
    referrer, created = await user_service.get_or_create(session, 555, "ref_user")
    assert created and referrer.referral_code
    same, created_again = await user_service.get_or_create(session, 555, "renamed")
    assert not created_again and same.id == referrer.id and same.username == "renamed"

    invited, _ = await user_service.get_or_create(session, 556, None, f"ref_{referrer.referral_code}")
    assert invited.referred_by_id == referrer.id
    bad, _ = await user_service.get_or_create(session, 557, None, "ref_' OR 1=1 --")
    assert bad.referred_by_id is None
    assert not invited.is_registered


async def test_delete_user(session):
    a, b, match = await _pair(session)
    await chat_service.block_partner(session, a, match)
    await moderation_service.report_partner(session, b, match.id, "spam", 5, 24)
    await chat_service.end_active_match(session, a.id, EndReason.DELETED)

    a_id, match_id = a.id, match.id
    await user_service.delete_user(session, a)
    session.expire_all()

    assert await user_repo.get_by_id(session, a_id) is None
    assert await session.scalar(select(func.count(BlockedUser.id)).where(BlockedUser.blocker_id == a_id)) == 0
    assert await session.scalar(select(func.count(ChatQueue.id)).where(ChatQueue.user_id == a_id)) == 0
    m = await session.get(AnonymousMatch, match_id)
    assert a_id not in (m.user_a_id, m.user_b_id)
    report = (await session.execute(select(Report))).scalar_one()
    assert report.reported_id is None  # kept for moderation, unlinked from the person


async def test_cleanup_old_matches(session):
    a, b, match = await _pair(session)
    await chat_service.end_active_match(session, a.id, EndReason.STOP)
    match.ended_at = match.ended_at - timedelta(days=100)
    await session.commit()
    assert await moderation_service.cleanup_old_matches(session, 90) == 1
