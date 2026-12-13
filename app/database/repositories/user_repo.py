from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import User


async def get_by_id(session: AsyncSession, user_id: int) -> User | None:
    return await session.get(User, user_id)


async def get_by_telegram_id(session: AsyncSession, telegram_id: int) -> User | None:
    result = await session.execute(select(User).where(User.telegram_id == telegram_id))
    return result.scalar_one_or_none()


async def get_by_referral_code(session: AsyncSession, code: str) -> User | None:
    result = await session.execute(select(User).where(User.referral_code == code))
    return result.scalar_one_or_none()


async def referral_code_exists(session: AsyncSession, code: str) -> bool:
    result = await session.execute(select(User.id).where(User.referral_code == code))
    return result.first() is not None


async def count_all(session: AsyncSession) -> int:
    return int(await session.scalar(select(func.count(User.id))) or 0)
