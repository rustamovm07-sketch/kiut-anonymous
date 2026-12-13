"""v22 staff panel inside the bot (/admin, /panel or the "Staff panel" button).

One screen per job, each behind the same permission the web admin panel checks
(admin_service.PERMISSIONS), so the narrow roles see only their part:
  moderator / admin  - dashboard, statistics, reports, support, Student Voice, events, find a user (+ ban)
  organizer          - events waiting for approval
  university         - Student Voice inbox (no authors: the case table holds none)
  uni_viewer         - Student Voice numbers only
Heavier work (moderation queue, case answers, roles, broadcasts) opens the web admin panel.
Every action is written to admin_logs by the services it calls.
"""

from __future__ import annotations

import html
import logging

from aiogram import Bot, F, Router
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.handlers.notify import notify_ban, report_text
from app.bot.keyboards import inline
from app.bot.keyboards.callbacks import PanelCB
from app.bot.utils import format_dt
from app.core.config import get_settings
from app.database.models import User
from app.database.repositories import report_repo
from app.localization import LANGUAGE_NAMES, t
from app.services import admin_service, events_service, moderation_service, planner_service, support_service, voice_service
from app.services.errors import ServiceError

logger = logging.getLogger(__name__)
router = Router(name="panel")
router.message.filter(F.chat.type == "private")

LIST_LIMIT = 8


class FindUser(StatesGroup):
    query = State()


def perms_of(user: User | None) -> frozenset[str]:
    if user is None:
        return frozenset()
    return admin_service.PERMISSIONS[admin_service.role_of(user, get_settings())]


def _url() -> str:
    return get_settings().webapp_url


async def _show(target: Message | CallbackQuery, text: str, markup) -> None:
    if isinstance(target, CallbackQuery):
        await target.answer()
        try:
            await target.message.edit_text(text, reply_markup=markup, disable_web_page_preview=True)
            return
        except Exception:
            pass
        await target.message.answer(text, reply_markup=markup, disable_web_page_preview=True)
        return
    await target.answer(text, reply_markup=markup, disable_web_page_preview=True)


async def _deny(target: Message | CallbackQuery, lang: str) -> None:
    if isinstance(target, CallbackQuery):
        await target.answer(t(lang, "admin_forbidden"), show_alert=True)
    else:
        await target.answer(t(lang, "admin_forbidden"))


# ------------------------------------------------------------------ home

async def _counts(session: AsyncSession, perms: frozenset[str]) -> dict:
    counts: dict[str, int] = {}
    if perms & {"stats", "reports", "moderate", "support"}:
        counts.update(await admin_service.counts(session))
    if "voice" in perms or "voice_stats" in perms:
        counts["voice"] = await voice_service.count_open(session)
    if "events" in perms:
        counts["events"] = await events_service.count_pending(session)
    return counts


async def home_text(session: AsyncSession, user: User, lang: str, perms: frozenset[str], online: int, counts: dict) -> str:
    role = admin_service.role_of(user, get_settings())
    lines = [t(lang, "panel_title", role=t(lang, f"app_role_{role}")), ""]
    if "stats" in perms:
        s = await moderation_service.get_stats(session)
        lines.append(t(lang, "panel_users", total=s.total_users, new=s.new_today, active=s.active_today))
        lines.append(t(lang, "panel_live", online=online, chats=s.active_chats, queue=s.in_queue))
        lines.append("")
    queue = []
    if "reports" in perms:
        queue.append(t(lang, "panel_q_reports", n=counts.get("reports", 0)))
    if "moderate" in perms:
        queue.append(t(lang, "panel_q_pending", n=counts.get("pending", 0)))
    if "support" in perms:
        queue.append(t(lang, "panel_q_support", n=counts.get("support", 0)))
    if "voice" in perms or "voice_stats" in perms:
        queue.append(t(lang, "panel_q_voice", n=counts.get("voice", 0)))
    if "events" in perms:
        queue.append(t(lang, "panel_q_events", n=counts.get("events", 0)))
    if queue:
        lines.append(t(lang, "panel_queues"))
        lines += queue
    else:
        lines.append(t(lang, "panel_all_clear"))
    lines += ["", t(lang, "panel_hint")]
    return "\n".join(lines)


async def show_panel(target: Message | CallbackQuery, session: AsyncSession, user: User | None, lang: str, hub=None) -> None:
    perms = perms_of(user)
    if not perms:
        await _deny(target, lang)
        return
    counts = await _counts(session, perms)
    online = hub.online_count() if hub is not None else 0
    await _show(target, await home_text(session, user, lang, perms, online, counts),
                inline.panel_home(lang, _url(), perms, counts))


@router.message(Command("admin", "panel"))
async def cmd_panel(message: Message, session: AsyncSession, user: User | None, lang: str, state: FSMContext,
                    hub=None) -> None:
    await state.clear()
    await show_panel(message, session, user, lang, hub)


# ------------------------------------------------------------------ screens

async def stats_text(session: AsyncSession, lang: str, online: int) -> str:
    d = await admin_service.dashboard(session, online)
    g = await admin_service.growth_stats(session)
    p = await planner_service.stats(session)
    v = await voice_service.stats(session, 30)
    return t(lang, "panel_stats", total=d["total_users"], new=d["new_today"], active=d["active_today"],
             active7=d["active_7d"], online=online, chats=d["active_chats"], queue=d["in_queue"],
             posts=d["posts"], polls=d["polls"], pending=d["pending_content"], reports=d["open_reports"],
             banned=d["banned"], premium=d["premium"], invited=g["referrals"]["invited"],
             qualified=g["referrals"]["qualified"], tt_users=p["timetable_users"], classes=p["classes"],
             open_tasks=p["open_tasks"], done_tasks=p["done_tasks"], voice_total=v.get("total", 0),
             voice_answered=v.get("answered", 0))


async def voice_text(session: AsyncSession, lang: str, perms: frozenset[str]) -> str:
    stats = await voice_service.stats(session, 30)
    by_status = stats.get("by_status", {})
    still_open = sum(by_status.get(s, 0) for s in ("new", "under_review", "needs_info"))
    median = stats.get("median_response_hours")
    lines = [t(lang, "panel_voice_title"), "",
             t(lang, "panel_voice_stats", total=stats.get("total", 0), open=still_open,
               answered=stats.get("answered", 0), median="—" if median is None else median)]
    if "voice" not in perms:  # uni_viewer: numbers only, never texts
        return "\n".join(lines)
    page = await voice_service.list_cases(session, "open", "", 0, LIST_LIMIT)
    if not page["items"]:
        lines += ["", t(lang, "panel_voice_empty")]
        return "\n".join(lines)
    lines.append("")
    for case in page["items"]:
        title = case.title if len(case.title) <= 70 else case.title[:69] + "…"
        lines.append(f"• <code>{case.code}</code> · {t(lang, 'app_voice_cat_' + case.category)} · "
                     f"<i>{t(lang, 'app_voice_status_' + case.status)}</i>\n  {html.escape(title)}")
    if page["total"] > LIST_LIMIT:
        lines.append(t(lang, "panel_more", n=page["total"] - LIST_LIMIT))
    return "\n".join(lines)


def event_text(lang: str, e) -> str:
    when = format_dt(e.starts_at)
    venue = f" · {html.escape(e.venue)}" if e.venue else ""
    org = f"\n{t(lang, 'panel_event_org')}: {html.escape(e.organizer)}" if e.organizer else ""
    desc = e.description if len(e.description) <= 400 else e.description[:399] + "…"
    return (f"🎉 <b>{html.escape(e.title)}</b>\n<i>{when}{venue} · {t(lang, 'app_event_cat_' + e.category)}</i>"
            f"{org}\n\n{html.escape(desc)}").strip()


@router.callback_query(PanelCB.filter())
async def on_panel(callback: CallbackQuery, callback_data: PanelCB, session: AsyncSession, user: User | None,
                   lang: str, state: FSMContext, bot: Bot, hub=None, notifier=None) -> None:
    perms = perms_of(user)
    action = callback_data.action
    if not perms:
        await _deny(callback, lang)
        return
    online = hub.online_count() if hub is not None else 0

    if action == "home":
        await state.clear()
        await show_panel(callback, session, user, lang, hub)
    elif action == "stats" and "stats" in perms:
        await _show(callback, await stats_text(session, lang, online),
                    inline.panel_back(lang, _url(), "admin", refresh="stats"))
    elif action == "voice" and perms & {"voice", "voice_stats"}:
        await _show(callback, await voice_text(session, lang, perms), inline.panel_back(lang, _url(), "admin", refresh="voice"))
    elif action == "reports" and "reports" in perms:
        reports = await report_repo.list_open(session, limit=LIST_LIMIT)
        await _show(callback, t(lang, "panel_reports_title", n=len(reports)) if reports else t(lang, "admin_no_reports"),
                    inline.panel_back(lang, refresh="reports"))
        for report in reports:
            await callback.message.answer(report_text(lang, report), reply_markup=inline.admin_report_actions(lang, report.id))
    elif action == "support" and "support" in perms:
        page = await support_service.list_tickets(session, "open", 0, LIST_LIMIT)
        await _show(callback, t(lang, "panel_support_title", n=page["total"]) if page["rows"] else t(lang, "panel_support_empty"),
                    inline.panel_back(lang, refresh="support"))
        from app.bot.notifier import support_staff_text

        for ticket, author, _profile in page["rows"]:
            await callback.message.answer(support_staff_text(lang, ticket, author),
                                          reply_markup=inline.support_staff(lang, ticket.id))
    elif action == "events" and "events" in perms:
        page = await events_service.staff_list(session, "pending", 0, LIST_LIMIT)
        rows = page["items"]
        await _show(callback, t(lang, "panel_events_title", n=page["total"]) if rows else t(lang, "panel_events_empty"),
                    inline.panel_back(lang, _url(), "admin", refresh="events"))
        if rows:
            ids = [r["id"] for r in rows]
            for event_id in ids:
                event = await events_service.get(session, event_id)
                await callback.message.answer(event_text(lang, event), reply_markup=inline.panel_event(lang, event.id))
    elif action in ("ev_pub", "ev_rej") and "events" in perms:
        status = "published" if action == "ev_pub" else "rejected"
        try:
            event = await events_service.set_status(session, user, callback_data.item, status)
        except ServiceError:
            await callback.answer(t(lang, "admin_report_gone"), show_alert=True)
            return
        if notifier is not None and event.created_by and event.created_by != user.id:
            notifier.user(event.created_by, "notify_event_" + status, title=html.escape(event.title))
        await callback.answer(t(lang, "panel_event_" + status))
        try:
            await callback.message.edit_text(event_text(lang, event) + "\n\n<b>" + t(lang, "panel_event_" + status) + "</b>",
                                             reply_markup=None)
        except Exception:
            pass
    elif action == "find" and "users" in perms:
        await state.set_state(FindUser.query)
        await _show(callback, t(lang, "panel_find_prompt"), inline.panel_back(lang))
    elif action in ("ban", "unban") and "ban" in perms:
        await _ban_action(callback, callback_data, session, user, lang, perms, bot, hub)
    else:
        await callback.answer(t(lang, "admin_forbidden"), show_alert=True)


# ------------------------------------------------------------------ users

def user_text(lang: str, target: User) -> str:
    if target.is_banned_now():
        ban = format_dt(target.ban_until) if target.ban_until else t(lang, "admin_permanent")
        ban += f" ({html.escape(target.ban_reason or '-')})"
    else:
        ban = t(lang, "admin_none")
    yes, no = t(lang, "admin_yes"), t(lang, "admin_no")
    return t(lang, "admin_user", id=target.id, telegram_id=target.telegram_id,
             username=html.escape(f"@{target.username}") if target.username else "-",
             language=LANGUAGE_NAMES.get(target.language or "", "-"), created=format_dt(target.created_at),
             last_active=format_dt(target.last_active_at), chats=target.chats_count, messages=target.messages_sent,
             ban=ban, bot_blocked=yes if target.bot_blocked else no)


def _is_staff(target: User) -> bool:
    return admin_service.role_of(target, get_settings()) != admin_service.ROLE_USER


@router.message(StateFilter(FindUser.query), F.text, ~F.text.startswith("/"))
async def on_find(message: Message, session: AsyncSession, user: User | None, lang: str, state: FSMContext) -> None:
    perms = perms_of(user)
    if "users" not in perms:
        await state.clear()
        return
    found = await admin_service.find_users(session, message.text[:64])
    if not found:
        await message.answer(t(lang, "admin_user_not_found"), reply_markup=inline.panel_user(lang, 0, False, frozenset()))
        return
    await state.clear()
    for target in found[:3]:
        markup = inline.panel_user(lang, target.id, target.is_banned_now(), perms if not _is_staff(target) else frozenset())
        await message.answer(user_text(lang, target), reply_markup=markup)
        report_repo.add_admin_log(session, message.from_user.id, "view_user", target.id, "bot panel")
    await session.commit()


async def _ban_action(callback: CallbackQuery, data: PanelCB, session: AsyncSession, user: User, lang: str,
                      perms: frozenset[str], bot: Bot, hub) -> None:
    from app.database.repositories import user_repo

    target = await user_repo.get_by_id(session, data.item)
    if target is None:
        await callback.answer(t(lang, "admin_user_not_found"), show_alert=True)
        return
    if _is_staff(target) or target.id == user.id:
        await callback.answer(t(lang, "panel_ban_staff"), show_alert=True)
        return
    if data.action == "unban":
        await moderation_service.unban_user(session, target, callback.from_user.id)
        await callback.answer(t(lang, "admin_unbanned_ok", id=target.id))
    else:
        if data.value not in admin_service.BAN_DURATIONS or (data.value == "perm" and "ban_perm" not in perms):
            await callback.answer(t(lang, "admin_forbidden"), show_alert=True)
            return
        await moderation_service.ban_user(session, target, admin_service.BAN_DURATIONS[data.value], "bot panel",
                                          callback.from_user.id)
        await notify_ban(bot, session, target)
        if hub is not None:
            await hub.on_user_removed(target.id, banned=True)
        until = format_dt(target.ban_until) if target.ban_until else t(lang, "admin_permanent")
        await callback.answer(t(lang, "admin_banned_ok", id=target.id, until=until), show_alert=True)
        logger.info("staff %s banned user id=%s from the bot panel", callback.from_user.id, target.id)
    try:
        await callback.message.edit_text(user_text(lang, target),
                                         reply_markup=inline.panel_user(lang, target.id, target.is_banned_now(), perms))
    except Exception:
        pass
