"""v21 reports for market listings, study resources and study groups.

One report per person and item. HIDE_AFTER reports from different people hide the item until a
moderator restores it (the same idea as posts). The reporter is never shown to the author.
"""

from __future__ import annotations

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import CampusReport, User

HIDE_AFTER = 3
TARGETS = ("listing", "resource", "group")


async def add(session: AsyncSession, user: User, target: str, item) -> bool:
    """Record a report; returns True when the item got hidden by it."""
    assert target in TARGETS
    session.add(CampusReport(target=target, target_id=item.id, user_id=user.id))
    try:
        await session.flush()
    except IntegrityError:  # already reported by this person
        await session.rollback()
        return False
    count = int(await session.scalar(select(func.count(CampusReport.id)).where(
        CampusReport.target == target, CampusReport.target_id == item.id)) or 0)
    item.reports = count
    hidden = count >= HIDE_AFTER and item.status != "hidden"
    if hidden:
        item.status = "hidden"
    await session.commit()
    return hidden


async def clear(session: AsyncSession, target: str, item_id: int) -> None:
    await session.execute(delete(CampusReport).where(CampusReport.target == target, CampusReport.target_id == item_id))
