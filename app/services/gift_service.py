"""v24 "gift to everyone": Premium days and / or points for every registered student (or only
the active ones / only those without Premium), started by an admin from the panel.

Safe to stop at any moment: people are handled in id order, 100 at a time, and `last_user_id`
moves in the same transaction as their gifts. A run stopped by a restart is marked
"interrupted"; the admin continues it and it goes on after the last person who got the gift
(nobody gets it twice). The bot message respects each person's notification switch.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import timedelta

from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.database.base import utcnow
from app.database.models import SOURCE_GIFT_ALL, MassGift, User
from app.database.repositories import report_repo
from app.services import admin_service
from app.services.errors import ServiceError

logger = logging.getLogger(__name__)

SEGMENTS = ("all", "active_7d", "free")
DAYS_MAX = 365
POINTS_MAX = 100_000
BATCH = 100


def _filter(segment: str, now) -> list:
    not_banned = or_(User.is_banned.is_(False), (User.ban_until.is_not(None)) & (User.ban_until <= now))
    conds = [User.terms_accepted_at.is_not(None), not_banned]
    if segment == "active_7d":
        conds.append(User.last_active_at >= now - timedelta(days=7))
    elif segment == "free":
        conds.append(or_(User.is_premium.is_(False), User.premium_until.is_(None), User.premium_until <= now))
    return conds


async def count(session: AsyncSession, segment: str) -> int:
    if segment not in SEGMENTS:
        raise ServiceError("invalid", 400)
    return int(await session.scalar(select(func.count(User.id)).where(*_filter(segment, utcnow()))) or 0)


def card(g: MassGift) -> dict:
    return {"id": g.id, "segment": g.segment, "days": g.days, "points": g.points, "notify": g.notify,
            "status": g.status, "total": g.total, "done": g.done,
            "created": g.created_at.isoformat(), "finished": g.finished_at.isoformat() if g.finished_at else None}


async def runs(session: AsyncSession, limit: int = 10) -> list[dict]:
    rows = (await session.execute(select(MassGift).order_by(MassGift.id.desc()).limit(limit))).scalars()
    return [card(g) for g in rows]


def _number(value: object, high: int) -> int:
    if isinstance(value, bool):
        raise ServiceError("gift_bad_amount", 400)
    try:
        number = int(value or 0)
    except (TypeError, ValueError):
        raise ServiceError("gift_bad_amount", 400) from None
    if not 0 <= number <= high:
        raise ServiceError("gift_bad_amount", 400)
    return number


async def create(session: AsyncSession, settings: Settings, admin: User, data: dict) -> MassGift:
    admin_service.require(admin, settings, "gift_all")
    segment = data.get("segment") or "all"
    if segment not in SEGMENTS:
        raise ServiceError("invalid", 400)
    days, points = _number(data.get("days"), DAYS_MAX), _number(data.get("points"), POINTS_MAX)
    if not days and not points:
        raise ServiceError("gift_bad_amount", 400)
    if await session.scalar(select(MassGift.id).where(MassGift.status == "running")) is not None:
        raise ServiceError("gift_running", 409)
    gift = MassGift(segment=segment, days=days, points=points, notify=bool(data.get("notify", True)),
                    total=await count(session, segment), created_by=admin.telegram_id)
    session.add(gift)
    report_repo.add_admin_log(session, admin.telegram_id, "gift_all", None,
                              f"segment={segment} days={days} points={points} total={gift.total}")
    await session.commit()
    return gift


async def resume(session: AsyncSession, settings: Settings, admin: User, gift_id: int) -> MassGift:
    admin_service.require(admin, settings, "gift_all")
    gift = await session.get(MassGift, gift_id)
    if gift is None or gift.status != "interrupted":
        raise ServiceError("not_found", 404)
    if await session.scalar(select(MassGift.id).where(MassGift.status == "running")) is not None:
        raise ServiceError("gift_running", 409)
    gift.status, gift.finished_at = "running", None
    report_repo.add_admin_log(session, admin.telegram_id, "gift_all_resume", None, f"id={gift.id} from={gift.last_user_id}")
    await session.commit()
    return gift


async def interrupt_stale(session: AsyncSession) -> None:
    """On startup: a run left 'running' by the previous process waits for the admin to continue it."""
    await session.execute(update(MassGift).where(MassGift.status == "running").values(status="interrupted"))
    await session.commit()


async def run(session_factory: async_sessionmaker[AsyncSession], notifier, gift_id: int, rate: int = 20) -> None:
    from app.services import billing_service
    from app.services.mafia_service import reward_text

    gap = 1 / max(1, rate)
    status = "failed"
    try:
        while True:
            async with session_factory() as session:
                gift = await session.get(MassGift, gift_id)
                if gift is None or gift.status != "running":
                    return
                users = list((await session.execute(select(User).where(
                    User.id > gift.last_user_id, *_filter(gift.segment, utcnow())).order_by(User.id).limit(BATCH))).scalars())
                if not users:
                    break
                for user in users:
                    if gift.days:
                        await billing_service.extend_premium(session, user, gift.days, SOURCE_GIFT_ALL)
                    if gift.points:
                        await session.execute(update(User).where(User.id == user.id).values(points=User.points + gift.points))
                gift.last_user_id = users[-1].id
                gift.done += len(users)
                days, points, notify = gift.days, gift.points, gift.notify
                todo = [(u.id, u.language or "uz") for u in users]
                await session.commit()
            if notify and notifier is not None and getattr(notifier, "bot", None) is not None:
                send_now = getattr(notifier, "send_now", None)
                for uid, lang in todo:
                    rewards = reward_text(lang, points, days)
                    if send_now is not None:
                        await send_now(uid, "notify_gift_all", rewards=rewards, go="premium")
                    else:
                        notifier.user(uid, "notify_gift_all", rewards=rewards, go="premium")
                    await asyncio.sleep(gap)
        status = "done"
    except asyncio.CancelledError:
        status = "interrupted"
        raise
    except Exception:
        logger.exception("gift to everyone id=%s failed", gift_id)
        status = "interrupted"
    finally:
        async with session_factory() as session:
            await session.execute(update(MassGift).where(MassGift.id == gift_id, MassGift.status == "running").values(
                status=status, finished_at=utcnow() if status == "done" else None))
            await session.commit()
        logger.info("gift to everyone id=%s: %s", gift_id, status)
