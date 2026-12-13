from __future__ import annotations

from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import REPORT_OPEN, AdminLog, Report


async def get(session: AsyncSession, report_id: int) -> Report | None:
    return await session.get(Report, report_id)


async def exists_for_match(session: AsyncSession, reporter_id: int, match_id: int) -> bool:
    result = await session.execute(
        select(Report.id).where(Report.reporter_id == reporter_id, Report.match_id == match_id)
    )
    return result.first() is not None


async def count_distinct_reporters_since(
    session: AsyncSession, reported_id: int, since: datetime
) -> int:
    value = await session.scalar(
        select(func.count(func.distinct(Report.reporter_id))).where(
            Report.reported_id == reported_id,
            Report.created_at >= since,
            Report.status == REPORT_OPEN,
        )
    )
    return int(value or 0)


async def list_open(session: AsyncSession, limit: int = 10) -> list[Report]:
    result = await session.execute(
        select(Report)
        .where(Report.status == REPORT_OPEN)
        .order_by(Report.created_at.desc())
        .limit(limit)
    )
    return list(result.scalars())


async def count_open(session: AsyncSession) -> int:
    return int(
        await session.scalar(select(func.count(Report.id)).where(Report.status == REPORT_OPEN))
        or 0
    )


def add_admin_log(
    session: AsyncSession,
    admin_telegram_id: int,
    action: str,
    target_user_id: int | None = None,
    details: str | None = None,
) -> None:
    session.add(
        AdminLog(
            admin_telegram_id=admin_telegram_id,
            action=action,
            target_user_id=target_user_id,
            details=details,
        )
    )
