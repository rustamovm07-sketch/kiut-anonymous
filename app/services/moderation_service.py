"""Reports, bans and admin statistics."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.base import utcnow
from app.database.models import (
    MATCH_ACTIVE,
    REPORT_DISMISSED,
    REPORT_OPEN,
    REPORT_REASONS,
    REPORT_RESOLVED,
    TARGET_CHAT_PARTNER,
    AnonymousMatch,
    ChatQueue,
    Report,
    User,
)
from app.database.repositories import chat_repo, report_repo, user_repo
from app.services import chat_service
from app.services.chat_service import EndReason, EndResult

logger = logging.getLogger(__name__)


class ReportStatus(StrEnum):
    CREATED = "created"
    DUPLICATE = "duplicate"
    INVALID = "invalid"


@dataclass(slots=True)
class ReportOutcome:
    status: ReportStatus
    report: Report | None = None
    reported: User | None = None
    auto_banned: bool = False
    ban_ended_chat: EndResult | None = None


@dataclass(slots=True)
class BanOutcome:
    user: User
    ended_chat: EndResult | None = None


async def report_partner(
    session: AsyncSession,
    reporter: User,
    match_id: int,
    reason: str,
    auto_ban_threshold: int,
    auto_ban_hours: int,
) -> ReportOutcome:
    if reason not in REPORT_REASONS:
        return ReportOutcome(ReportStatus.INVALID)
    match = await chat_service.get_match_for_participant(session, match_id, reporter.id)
    if match is None:
        return ReportOutcome(ReportStatus.INVALID)
    reported_id = match.partner_of(reporter.id)
    if reported_id is None:
        return ReportOutcome(ReportStatus.INVALID)
    if await report_repo.exists_for_match(session, reporter.id, match.id):
        return ReportOutcome(ReportStatus.DUPLICATE)

    report = Report(
        reporter_id=reporter.id,
        reported_id=reported_id,
        match_id=match.id,
        target_type=TARGET_CHAT_PARTNER,
        reason=reason,
    )
    session.add(report)
    # Reporting also blocks, so the two are never matched again.
    await chat_repo.add_block(session, reporter.id, reported_id, match.id)
    await session.commit()
    logger.info("report id=%s created reason=%s", report.id, reason)

    reported = await user_repo.get_by_id(session, reported_id)
    outcome = ReportOutcome(ReportStatus.CREATED, report=report, reported=reported)

    if reported is not None and not reported.is_banned_now():
        since = utcnow() - timedelta(hours=24)
        count = await report_repo.count_distinct_reporters_since(session, reported_id, since)
        if count >= auto_ban_threshold:
            ban = await ban_user(
                session,
                reported,
                timedelta(hours=auto_ban_hours),
                reason=f"auto: {count} reports in 24h",
                admin_telegram_id=None,
            )
            outcome.auto_banned = True
            outcome.ban_ended_chat = ban.ended_chat
            logger.warning("user id=%s auto-banned after %s reports", reported_id, count)
    return outcome


async def ban_user(
    session: AsyncSession,
    user: User,
    duration: timedelta | None,
    reason: str,
    admin_telegram_id: int | None,
) -> BanOutcome:
    user.is_banned = True
    user.ban_until = utcnow() + duration if duration else None
    user.ban_reason = reason[:255]
    await chat_repo.remove_from_queue(session, user.id)
    report_repo.add_admin_log(
        session,
        admin_telegram_id or 0,  # 0 = system
        "ban" if admin_telegram_id else "auto_ban",
        user.id,
        f"until={user.ban_until.isoformat() if user.ban_until else 'permanent'}; {reason}"[:1000],
    )
    await session.commit()
    ended = await chat_service.end_all_matches(session, user.id, EndReason.BANNED)
    return BanOutcome(user=user, ended_chat=ended[0] if ended else None)


async def unban_user(session: AsyncSession, user: User, admin_telegram_id: int) -> None:
    user.is_banned = False
    user.ban_until = None
    user.ban_reason = None
    report_repo.add_admin_log(session, admin_telegram_id, "unban", user.id)
    await session.commit()


async def resolve_report(
    session: AsyncSession,
    report_id: int,
    action: str,
    admin_telegram_id: int,
) -> tuple[Report, BanOutcome | None] | None:
    """action: 'dismiss' or a ban duration accepted by ban_user ('1d', '7d', 'perm')."""
    report = await report_repo.get(session, report_id)
    if report is None or report.status != REPORT_OPEN:
        return None

    ban: BanOutcome | None = None
    if action == "dismiss":
        report.status = REPORT_DISMISSED
    else:
        durations = {"1d": timedelta(days=1), "7d": timedelta(days=7), "perm": None}
        if action not in durations:
            raise ValueError(f"unknown action {action!r}")
        report.status = REPORT_RESOLVED
        if report.reported_id is not None:
            reported = await user_repo.get_by_id(session, report.reported_id)
            if reported is not None:
                report.resolution = f"ban_{action}"
                ban = await ban_user(
                    session,
                    reported,
                    durations[action],
                    reason=f"report #{report.id}: {report.reason}",
                    admin_telegram_id=admin_telegram_id,
                )
    report.resolved_at = utcnow()
    report.resolved_by = admin_telegram_id
    report.resolution = report.resolution or action
    report_repo.add_admin_log(
        session, admin_telegram_id, f"report_{action}", report.reported_id, f"report #{report.id}"
    )
    await session.commit()
    return report, ban


@dataclass(slots=True)
class Stats:
    total_users: int = 0
    new_today: int = 0
    active_today: int = 0
    active_chats: int = 0
    in_queue: int = 0
    open_reports: int = 0
    banned: int = 0


async def get_stats(session: AsyncSession, now: datetime | None = None) -> Stats:
    now = now or utcnow()
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)

    async def scalar(stmt) -> int:
        return int(await session.scalar(stmt) or 0)

    return Stats(
        total_users=await user_repo.count_all(session),
        new_today=await scalar(select(func.count(User.id)).where(User.created_at >= day_start)),
        active_today=await scalar(
            select(func.count(User.id)).where(User.last_active_at >= day_start)
        ),
        active_chats=await scalar(
            select(func.count(AnonymousMatch.id)).where(AnonymousMatch.status == MATCH_ACTIVE)
        ),
        in_queue=await scalar(select(func.count(ChatQueue.id))),
        open_reports=await report_repo.count_open(session),
        banned=await scalar(
            select(func.count(User.id)).where(
                User.is_banned.is_(True),
                (User.ban_until.is_(None)) | (User.ban_until > now),
            )
        ),
    )


async def cleanup_old_matches(session: AsyncSession, retention_days: int) -> int:
    """Delete metadata of chats that ended more than `retention_days` ago."""
    threshold = utcnow() - timedelta(days=retention_days)
    result = await session.execute(
        delete(AnonymousMatch).where(
            AnonymousMatch.status != MATCH_ACTIVE, AnonymousMatch.ended_at < threshold
        )
    )
    await session.commit()
    return result.rowcount or 0
