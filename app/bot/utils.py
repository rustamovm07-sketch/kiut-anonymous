"""Shared helpers for bot handlers."""

from __future__ import annotations

import asyncio
import html
import logging
from datetime import datetime

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError, TelegramRetryAfter
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.text import TASHKENT_TZ
from app.database.models import User
from app.localization import DEFAULT_LANGUAGE, t
from app.services import user_service

logger = logging.getLogger(__name__)


def format_dt(value: datetime | None) -> str:
    if value is None:
        return "-"
    return value.astimezone(TASHKENT_TZ).strftime("%d.%m.%Y %H:%M")


def ban_text(user: User, lang: str) -> str:
    reason = html.escape(user.ban_reason or "-")
    if user.ban_until is None:
        return t(lang, "banned_perm", reason=reason)
    return t(lang, "banned_temp", until=format_dt(user.ban_until), reason=reason)


def user_lang(user: User | None) -> str:
    return user.language if user is not None and user.language else DEFAULT_LANGUAGE


async def safe_send(bot: Bot, session: AsyncSession, user: User, text: str, **kwargs) -> bool:
    """Send a message; on 'bot blocked by user' mark the user unreachable."""
    for attempt in range(2):
        try:
            await bot.send_message(user.telegram_id, text, **kwargs)
            return True
        except TelegramRetryAfter as exc:
            if attempt == 0:
                await asyncio.sleep(exc.retry_after)
                continue
            return False
        except TelegramForbiddenError:
            await user_service.mark_bot_blocked(session, user.id)
            return False
        except TelegramBadRequest as exc:
            logger.warning("send to user id=%s failed: %s", user.id, exc.message)
            return False
    return False
