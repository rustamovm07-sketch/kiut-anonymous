"""Text commands for ADMIN_IDS (/stats, /reports, /user, /ban, /unban; /commands lists them).

v22: /admin opens the button panel (panel.py) for every staff role; these stay as shortcuts."""

from __future__ import annotations

import html
import logging

from aiogram import Bot, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.filters.text import IsAdmin
from app.bot.handlers.notify import notify_ban, report_text
from app.bot.keyboards import inline
from app.bot.keyboards.callbacks import AdminReportCB
from app.bot.utils import format_dt
from app.core.security import parse_duration
from app.database.repositories import report_repo, user_repo
from app.localization import LANGUAGE_NAMES, t
from app.services import moderation_service
from app.webapp.hub import ChatHub

logger = logging.getLogger(__name__)
router = Router(name="admin")
router.message.filter(IsAdmin())
# v22: report buttons are checked per permission inside the handler (moderators may act on
# reports from the staff panel too; a permanent ban needs "ban_perm").


def _parse_user_id(raw: str) -> int | None:
    raw = raw.strip().lstrip("#")
    return int(raw) if raw.isdigit() and len(raw) <= 18 else None


@router.message(Command("commands"))
async def cmd_admin(message: Message, lang: str) -> None:
    await message.answer(t(lang, "admin_help"))


@router.message(Command("stats"))
async def cmd_stats(message: Message, session: AsyncSession, lang: str, hub: ChatHub | None = None) -> None:
    s = await moderation_service.get_stats(session)
    await message.answer(
        t(
            lang,
            "admin_stats",
            total=s.total_users,
            new_today=s.new_today,
            active_today=s.active_today,
            active_chats=s.active_chats,
            in_queue=s.in_queue,
            open_reports=s.open_reports,
            banned=s.banned,
            online=hub.online_count() if hub else 0,
        )
    )


@router.message(Command("reports"))
async def cmd_reports(message: Message, session: AsyncSession, lang: str) -> None:
    reports = await report_repo.list_open(session, limit=10)
    if not reports:
        await message.answer(t(lang, "admin_no_reports"))
        return
    for report in reports:
        await message.answer(
            report_text(lang, report), reply_markup=inline.admin_report_actions(lang, report.id)
        )


@router.message(Command("user"))
async def cmd_user(message: Message, command: CommandObject, session: AsyncSession, lang: str) -> None:
    user_id = _parse_user_id(command.args or "")
    if user_id is None:
        await message.answer(t(lang, "admin_user_usage"))
        return
    target = await user_repo.get_by_id(session, user_id)
    if target is None:
        await message.answer(t(lang, "admin_user_not_found"))
        return
    if target.is_banned_now():
        ban = format_dt(target.ban_until) if target.ban_until else t(lang, "admin_permanent")
        ban += f" ({html.escape(target.ban_reason or '-')})"
    else:
        ban = t(lang, "admin_none")
    yes, no = t(lang, "admin_yes"), t(lang, "admin_no")
    await message.answer(
        t(
            lang,
            "admin_user",
            id=target.id,
            telegram_id=target.telegram_id,
            username=html.escape(f"@{target.username}") if target.username else "-",
            language=LANGUAGE_NAMES.get(target.language or "", "-"),
            created=format_dt(target.created_at),
            last_active=format_dt(target.last_active_at),
            chats=target.chats_count,
            messages=target.messages_sent,
            ban=ban,
            bot_blocked=yes if target.bot_blocked else no,
        )
    )
    report_repo.add_admin_log(session, message.from_user.id, "view_user", target.id)
    await session.commit()


@router.message(Command("ban"))
async def cmd_ban(
    message: Message,
    command: CommandObject,
    bot: Bot,
    session: AsyncSession,
    lang: str,
    hub: ChatHub | None = None,
) -> None:
    parts = (command.args or "").split(maxsplit=2)
    if len(parts) < 2:
        await message.answer(t(lang, "admin_ban_usage"))
        return
    user_id = _parse_user_id(parts[0])
    try:
        duration = parse_duration(parts[1])
    except ValueError:
        await message.answer(t(lang, "admin_ban_usage"))
        return
    target = await user_repo.get_by_id(session, user_id) if user_id else None
    if target is None:
        await message.answer(t(lang, "admin_user_not_found"))
        return
    reason = parts[2][:255] if len(parts) > 2 else "admin"
    await moderation_service.ban_user(session, target, duration, reason, message.from_user.id)
    await notify_ban(bot, session, target)
    if hub is not None:
        await hub.on_user_removed(target.id, banned=True)
    until = format_dt(target.ban_until) if target.ban_until else t(lang, "admin_permanent")
    await message.answer(t(lang, "admin_banned_ok", id=target.id, until=until))
    logger.info("admin %s banned user id=%s", message.from_user.id, target.id)


@router.message(Command("unban"))
async def cmd_unban(message: Message, command: CommandObject, session: AsyncSession, lang: str) -> None:
    user_id = _parse_user_id(command.args or "")
    if user_id is None:
        await message.answer(t(lang, "admin_unban_usage"))
        return
    target = await user_repo.get_by_id(session, user_id)
    if target is None:
        await message.answer(t(lang, "admin_user_not_found"))
        return
    await moderation_service.unban_user(session, target, message.from_user.id)
    await message.answer(t(lang, "admin_unbanned_ok", id=target.id))


@router.callback_query(AdminReportCB.filter())
async def on_report_action(
    callback: CallbackQuery,
    callback_data: AdminReportCB,
    bot: Bot,
    session: AsyncSession,
    lang: str,
    hub: ChatHub | None = None,
    user=None,
) -> None:
    from app.core.config import get_settings
    from app.services import admin_service

    settings = get_settings()
    needed = "ban_perm" if callback_data.action == "perm" else "reports"
    if user is None or not admin_service.can(user, settings, needed):
        await callback.answer(t(lang, "admin_forbidden"), show_alert=True)
        return
    await callback.answer()
    if callback_data.action not in {"1d", "7d", "perm", "dismiss"} or callback.message is None:
        return
    result = await moderation_service.resolve_report(
        session, callback_data.report_id, callback_data.action, callback.from_user.id
    )
    if result is None:
        await callback.message.edit_reply_markup(reply_markup=None)
        await callback.message.answer(t(lang, "admin_report_gone"))
        return
    report, ban = result
    if ban is not None:
        await notify_ban(bot, session, ban.user)
        if hub is not None:
            await hub.on_user_removed(ban.user.id, banned=True)
    await callback.message.edit_text(
        report_text(lang, report)
        + "\n\n"
        + t(lang, "admin_report_done", id=report.id, action=html.escape(report.resolution or ""))
    )
