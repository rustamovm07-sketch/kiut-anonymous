"""Bot notifications used by the bot and by the Mini App hub."""

from __future__ import annotations

import logging

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.keyboards import inline
from app.bot.utils import ban_text, format_dt, safe_send, user_lang
from app.core.config import get_settings
from app.database.models import Report, User
from app.database.repositories import user_repo
from app.localization import t

logger = logging.getLogger(__name__)


async def admin_lang(session: AsyncSession, admin_telegram_id: int) -> str:
    return user_lang(await user_repo.get_by_telegram_id(session, admin_telegram_id))


def report_text(lang: str, report: Report, key: str = "admin_report") -> str:
    return t(
        lang,
        key,
        id=report.id,
        reason=t(lang, f"reason_{report.reason}"),
        reported=report.reported_id or "-",
        reporter=report.reporter_id or "-",
        match=report.match_id or "-",
        created=format_dt(report.created_at),
    )


async def notify_admins_about_report(bot: Bot, session: AsyncSession, report: Report | None) -> None:
    if report is None:
        return
    for admin_id in get_settings().admin_id_set:
        lang = await admin_lang(session, admin_id)
        try:
            await bot.send_message(
                admin_id,
                report_text(lang, report, "admin_new_report"),
                reply_markup=inline.admin_report_actions(lang, report.id),
            )
        except TelegramAPIError as exc:
            logger.warning("could not notify admin about report id=%s: %s", report.id, exc)


async def notify_ban(bot: Bot, session: AsyncSession, banned: User) -> None:
    await safe_send(bot, session, banned, ban_text(banned, user_lang(banned)))
