"""v7 bot menu: help, settings (language, notifications), rules, privacy and
"contact the team" (complaints, suggestions, questions, bug reports, ban appeals).

Staff (ADMIN_IDS + moderators/admins) answer support messages right in the bot.
"""

from __future__ import annotations

import html
import logging

from aiogram import F, Router
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.keyboards import inline
from app.bot.keyboards.callbacks import AttendCB, ContactCB, MenuCB, PlannerCB, QuestCB, SupportStaffCB
from app.core import release
from app.core.config import get_settings
from app.database.models import TICKET_KINDS, User
from app.localization import SUPPORTED_LANGUAGES, t
from app.services import admin_service, support_service, user_service
from app.services.errors import ServiceError

logger = logging.getLogger(__name__)
router = Router(name="menu")

NOTIFY_FIELDS = {"matches": "notify_matches", "comments": "notify_comments", "system": "notify_system"}


class ContactForm(StatesGroup):
    text = State()


class StaffAnswer(StatesGroup):
    text = State()


def _url() -> str:
    return get_settings().webapp_url


def is_staff(user: User | None) -> bool:
    return user is not None and admin_service.can(user, get_settings(), "support")


async def _show(target: Message | CallbackQuery, text: str, markup) -> None:
    """Edit the menu message in place when a button was pressed, else send a new one."""
    if isinstance(target, CallbackQuery):
        await target.answer()
        try:
            await target.message.edit_text(text, reply_markup=markup, disable_web_page_preview=True)
            return
        except Exception:
            await target.message.answer(text, reply_markup=markup, disable_web_page_preview=True)
            return
    await target.answer(text, reply_markup=markup, disable_web_page_preview=True)


# ------------------------------------------------------------------ screens

def is_panel_staff(user: User | None) -> bool:
    """v22: anyone with a staff role (moderator, admin, organizer, university, viewer) sees the panel button."""
    return user is not None and bool(admin_service.PERMISSIONS[admin_service.role_of(user, get_settings())])


async def show_home(target: Message | CallbackQuery, lang: str, user: User | None = None) -> None:
    await _show(target, t(lang, "bot_welcome"), inline.main_menu(lang, _url(), staff=is_panel_staff(user)))


async def show_help(target: Message | CallbackQuery, lang: str) -> None:
    s = get_settings()
    await _show(target, t(lang, "bot_help", searches=s.free_hourly_searches, chats=s.free_active_chats),
                inline.help_menu(lang, _url()))


# ------------------------------------------------------------------ v22 campus screens in the bot

def _when(moment) -> str:
    from app.core.text import TASHKENT_TZ

    return moment.astimezone(TASHKENT_TZ).strftime("%d.%m · %H:%M")


async def today_text(session: AsyncSession, user: User | None, lang: str) -> str:
    """Today's classes and the next deadlines (the student's own planner)."""
    from app.services import planner_service

    if user is None:
        return t(lang, "bot_need_start")
    data = await planner_service.today(session, user)
    day = t(lang, f"app_day_{data['weekday']}")
    parts = [t(lang, "bot_today_title", day=day, date=".".join(reversed(data["date"].split("-"))),
               week=t(lang, f"app_pl_week_{data['parity']}")), ""]
    if data["classes"]:
        for c in data["classes"]:
            mark = {"now": "🟢", "next": "🟡", "done": "▫️"}.get(c["state"], "🔹")
            room = f" · {html.escape(c['room'])}" if c["room"] else ""
            parts.append(f"{mark} <b>{c['starts']}–{c['ends']}</b> {html.escape(c['subject'])}"
                         f" <i>({t(lang, 'app_pl_kind_' + c['kind'])}{room})</i>")
    else:
        parts.append(t(lang, "bot_today_free" if data["has_classes"] else "bot_today_setup"))
    up = data.get("upcoming")
    if up:  # v22.1: today is over / free -> when the next classes are
        day_name = t(lang, "app_pl_tomorrow") if up["in_days"] == 1 else t(lang, f"app_day_{up['weekday']}")
        first = up["first"]
        parts += ["", t(lang, "bot_today_next", day=day_name, n=up["count"], time=first["starts"],
                        subject=html.escape(first["subject"]))]
    exam = data.get("exam")
    if exam:  # v23: the nearest exam with a day count
        key = "bot_exam_today" if exam["in_days"] <= 0 else "bot_exam_in"
        parts += ["", t(lang, key, title=html.escape(exam["title"]), n=exam["in_days"])]
    if data["tasks"]:
        parts += ["", t(lang, "bot_today_tasks")]
        from datetime import datetime

        for task in data["tasks"]:
            due = datetime.fromisoformat(task["due_at"])
            parts.append(f"⏰ <b>{_when(due)}</b> — {html.escape(task['title'])}"
                         f" <i>({t(lang, 'app_pl_task_' + task['kind'])})</i>")
    return "\n".join(parts)


async def show_today(target: Message | CallbackQuery, lang: str, session: AsyncSession, user: User | None) -> None:
    await _show(target, await today_text(session, user, lang), inline.campus_menu(lang, _url(), "planner", "today"))


def _ddmm(iso_day: str) -> str:
    return f"{iso_day[8:10]}.{iso_day[5:7]}"


async def week_text(session: AsyncSession, user: User | None, lang: str) -> str:
    """v23 /week: this study week's timetable, day by day (odd / even classes of this week only)."""
    from datetime import timedelta

    from app.services import planner_service

    if user is None:
        return t(lang, "bot_need_start")
    every = await planner_service.classes(session, user)
    if not every:
        return t(lang, "bot_today_setup")
    flip = await planner_service._flip_of(session, user)
    today = planner_service.now_local().date()
    monday = today - timedelta(days=today.weekday())
    parts = [t(lang, "bot_week_title", week=t(lang, f"app_pl_week_{planner_service.parity_of(today, flip)}")), ""]
    for offset in range(7):
        day = monday + timedelta(days=offset)
        rows = [e for e in every if planner_service.happens_on(e, day, flip)]
        if not rows:
            continue
        marker = " 👈" if day == today else ""
        parts.append(f"<b>{t(lang, f'app_day_{day.weekday()}')}, {_ddmm(day.isoformat())}</b>{marker}")
        for e in rows:
            room = f" · {html.escape(e.room)}" if e.room else ""
            parts.append(f"  {e.starts}–{e.ends} {html.escape(e.subject)} <i>({t(lang, 'app_pl_kind_' + e.kind)}{room})</i>")
        parts.append("")
    return "\n".join(parts).rstrip()


async def show_week(target: Message | CallbackQuery, lang: str, session: AsyncSession, user: User | None) -> None:
    await _show(target, await week_text(session, user, lang), inline.campus_menu(lang, _url(), "timetable", "week"))


DEADLINES_IN_BOT = 8


async def deadlines_view(session: AsyncSession, user: User | None, lang: str):
    """v23 /deadlines: the open tasks (overdue first), each with a "done" button."""
    from app.database.base import utcnow
    from app.services import planner_service

    if user is None:
        return t(lang, "bot_need_start"), inline.back_menu(lang, _url())
    open_tasks = [x for x in await planner_service.tasks(session, user) if not x.done][:DEADLINES_IN_BOT]
    if not open_tasks:
        return t(lang, "bot_deadlines_empty"), inline.tasks_list(lang, _url(), [])
    now = utcnow()
    parts = [t(lang, "bot_deadlines_title"), ""]
    for task in open_tasks:
        due = task.due_at
        left = due - now
        if left.total_seconds() < 0:
            when = t(lang, "bot_due_overdue")
        elif left.total_seconds() < 86400:
            when = t(lang, "bot_due_hours", n=max(1, round(left.total_seconds() / 3600)))
        else:
            when = t(lang, "bot_due_days", n=-(-int(left.total_seconds()) // 86400))
        subject = f" · {html.escape(task.subject)}" if task.subject else ""
        parts.append(f"⏰ <b>{html.escape(task.title)}</b>\n<i>{_when(due)} · {when} · "
                     f"{t(lang, 'app_pl_task_' + task.kind)}{subject}</i>")
    cards = [planner_service.task_card(x) for x in open_tasks]
    return "\n".join(parts), inline.tasks_list(lang, _url(), cards)


async def show_deadlines(target: Message | CallbackQuery, lang: str, session: AsyncSession, user: User | None) -> None:
    text, markup = await deadlines_view(session, user, lang)
    await _show(target, text, markup)


ATTENDANCE_BUTTONS = 5


async def attendance_view(session: AsyncSession, user: User | None, lang: str):
    """v23 /attendance: missed share per subject (with warnings) and buttons for unmarked classes."""
    from app.services import planner_service

    if user is None:
        return t(lang, "bot_need_start"), inline.back_menu(lang, _url())
    data = await planner_service.attendance(session, user)
    if not data["subjects"]:
        return t(lang, "bot_today_setup"), inline.attendance_menu(lang, _url(), [])
    parts = [t(lang, "bot_att_title"), ""]
    icons = {"over": "🔴", "near": "🟡", "ok": "🟢"}
    for s in data["subjects"]:
        if not s["total"]:
            continue
        parts.append(f"{icons[s['level']]} <b>{html.escape(s['subject'])}</b> — "
                     + t(lang, "bot_att_line", present=s["present"], absent=s["absent"], share=s["absent_share"]))
    if len(parts) == 2:
        parts.append(t(lang, "bot_att_none"))
    if data["limit"]:
        parts += ["", t(lang, "bot_att_limit", n=data["limit"])]
    pending = data["pending"][:ATTENDANCE_BUTTONS]
    if pending:
        parts += ["", t(lang, "bot_att_pending", n=data["pending_total"])]
        for c in pending:
            day = t(lang, "app_pl_today") if c["today"] else f"{t(lang, 'app_day_short_' + str(c['weekday']))} {_ddmm(c['day'])}"
            parts.append(f"• {day} · {c['starts']} {html.escape(c['subject'])}")
    return "\n".join(parts), inline.attendance_menu(lang, _url(), pending)


def _reward_text(lang: str, rewards: dict) -> str:
    from app.services.luxe_service import GIFTS

    parts = []
    if rewards.get("points"):
        parts.append(t(lang, "bot_reward_points", n=f"{rewards['points']:,}".replace(",", " ")))
    if rewards.get("premium_days"):
        parts.append(t(lang, "bot_reward_premium", n=rewards["premium_days"]))
    if rewards.get("gift") and rewards["gift"] in GIFTS:
        parts.append(t(lang, "bot_reward_gift"))
    return " + ".join(parts)


async def quests_view(session: AsyncSession, user: User | None, lang: str):
    """v23 /bonus: the quests, what they give and what is done."""
    from app.services import quest_service

    if user is None:
        return t(lang, "bot_need_start"), inline.back_menu(lang, _url())
    data = await quest_service.for_user(session, user)
    if not data["items"]:
        return t(lang, "bot_quests_empty"), inline.quests_menu(lang, _url(), [], data["reminders"])
    marks = {"approved": "✅", "pending": "⏳", "rejected": "↩️"}
    parts = [t(lang, "bot_quests_title"), ""]
    for q in data["items"]:
        mark = marks.get(q["status"], "🎯")
        line = f"{mark} <b>{html.escape(q['title'])}</b> — {_reward_text(lang, q['rewards'])}"
        if q["status"] == "pending":
            line += f"\n<i>{t(lang, 'bot_quest_pending')}</i>"
        elif q["status"] == "rejected":
            line += f"\n<i>{t(lang, 'bot_quest_rejected', note=html.escape(q['note'] or '—'))}</i>"
        elif q["status"] is None and q["verify"] == "proof":
            line += f"\n<i>{t(lang, 'bot_quest_proof_hint')}</i>"
        parts.append(line)
    parts += ["", t(lang, "bot_quests_done", done=data["done"], total=len(data["items"]))]
    return "\n".join(parts), inline.quests_menu(lang, _url(), data["items"], data["reminders"])


async def show_quests(target: Message | CallbackQuery, lang: str, session: AsyncSession, user: User | None) -> None:
    text, markup = await quests_view(session, user, lang)
    await _show(target, text, markup)


async def show_attendance(target: Message | CallbackQuery, lang: str, session: AsyncSession, user: User | None) -> None:
    text, markup = await attendance_view(session, user, lang)
    await _show(target, text, markup)


async def news_text(session: AsyncSession, lang: str) -> str:
    from app.services import news_service

    items = (await news_service.latest(session, lang, 0, 6))["items"]
    if not items:
        return t(lang, "bot_news_empty")
    lines = [t(lang, "bot_news_title"), ""]
    for n in items:
        date = f"{n['published'][8:10]}.{n['published'][5:7]} · " if n.get("published") else ""
        lines.append(f"📰 <a href=\"{html.escape(n['url'], quote=True)}\">{html.escape(n['title'])}</a>\n"
                     f"<i>{date}{html.escape(n['source'])}</i>")
    lines += ["", t(lang, "bot_news_note")]
    return "\n".join(lines)


async def show_news(target: Message | CallbackQuery, lang: str, session: AsyncSession) -> None:
    await _show(target, await news_text(session, lang), inline.campus_menu(lang, _url(), "news", "news"))


async def events_text(session: AsyncSession, user: User | None, lang: str) -> str:
    from app.services import events_service

    if user is None:
        return t(lang, "bot_need_start")
    items = (await events_service.upcoming(session, user, "all", 0, 6))["items"]
    if not items:
        return t(lang, "bot_events_empty")
    lines = [t(lang, "bot_events_title"), ""]
    from datetime import datetime

    for e in items:
        tag = t(lang, "bot_event_official") if e.get("official") else t(lang, "bot_event_community")
        venue = f" · {html.escape(e['venue'])}" if e.get("venue") else ""
        seats = ""
        if e.get("capacity"):
            seats = " · " + t(lang, "bot_event_seats", going=e.get("going", 0), capacity=e["capacity"])
        lines.append(f"📅 <b>{html.escape(e['title'])}</b>\n<i>{_when(datetime.fromisoformat(e['starts_at']))}{venue}"
                     f" · {tag}{seats}</i>")
    lines += ["", t(lang, "bot_events_note")]
    return "\n".join(lines)


async def show_events(target: Message | CallbackQuery, lang: str, session: AsyncSession, user: User | None) -> None:
    await _show(target, await events_text(session, user, lang), inline.campus_menu(lang, _url(), "events", "events"))


def about_text(lang: str) -> str:
    """Version, what is new in this release and what is planned (bot "About")."""
    data = release.about(lang)
    latest = data["changelog"][0]
    news = "\n".join(f"• {html.escape(item)}" for item in latest["items"])
    plans = "\n".join(f"• {html.escape(r['title'])} — <i>{t(lang, 'about_status_' + r['status'])}</i>"
                      for r in data["roadmap"][:4])
    return t(lang, "bot_about", version=data["version"], news=news, plans=plans)


async def show_about(target: Message | CallbackQuery, lang: str) -> None:
    await _show(target, about_text(lang), inline.about_menu(lang, _url()))


# v9: the questions people ask most (the full list with search is in the app: ?go=faq)
BOT_FAQ = (4, 6, 7, 10, 12, 13, 18, 19, 20, 21)


def faq_vars() -> dict:
    s = get_settings()
    return {
        "free_chats": s.free_active_chats, "premium_chats": s.premium_active_chats, "searches": s.free_hourly_searches,
        "history_free": s.chat_history_hours, "history_premium_days": round(s.chat_history_hours_premium / 24),
        "stories_free": s.free_stories_per_day, "stories_premium": s.premium_stories_per_day,
        "post_limit": s.post_daily_limit, "post_limit_premium": s.post_daily_limit_premium,
    }


def faq_text(lang: str) -> str:
    """Questions in bold, answers folded (expandable quotes): stays short in the chat."""
    values = faq_vars()
    parts = [t(lang, "bot_faq_title"), ""]
    for n in BOT_FAQ:
        parts.append(f"<b>❓ {html.escape(t(lang, f'app_faq_q_{n}'))}</b>")
        parts.append(f"<blockquote expandable>{html.escape(t(lang, f'app_faq_a_{n}', **values))}</blockquote>")
    parts.append(t(lang, "bot_faq_more"))
    return "\n".join(parts)


async def show_faq(target: Message | CallbackQuery, lang: str) -> None:
    await _show(target, faq_text(lang), inline.faq_menu(lang, _url()))


async def show_settings(target: Message | CallbackQuery, lang: str, session: AsyncSession, user: User | None) -> None:
    notify = {}
    if user is not None:
        values = await user_service.get_notify_settings(session, user)
        notify = {kind: bool(values.get(field, True)) for kind, field in NOTIFY_FIELDS.items()}
    await _show(target, t(lang, "bot_settings"), inline.settings_menu(lang, _url(), notify))


async def show_contact(target: Message | CallbackQuery, lang: str, user: User | None, state: FSMContext) -> None:
    await state.clear()
    if user is None:
        await _show(target, t(lang, "bot_need_start"), inline.back_menu(lang, _url()))
        return
    banned = user.is_banned_now()
    await _show(target, t(lang, "bot_contact_banned" if banned else "bot_contact"), inline.contact_kinds(lang, banned))


# ------------------------------------------------------------------ commands

@router.message(Command("help"))
async def cmd_help(message: Message, lang: str, state: FSMContext) -> None:
    await state.clear()
    await show_help(message, lang)


@router.message(Command("settings", "language"))
async def cmd_settings(message: Message, lang: str, session: AsyncSession, user: User | None, state: FSMContext) -> None:
    await state.clear()
    await show_settings(message, lang, session, user)


@router.message(Command("contact", "support", "report"))
async def cmd_contact(message: Message, lang: str, user: User | None, state: FSMContext) -> None:
    await show_contact(message, lang, user, state)


@router.message(Command("about", "version"))
async def cmd_about(message: Message, lang: str, state: FSMContext) -> None:
    await state.clear()
    await show_about(message, lang)


@router.message(Command("faq"))
async def cmd_faq(message: Message, lang: str, state: FSMContext) -> None:
    await state.clear()
    await show_faq(message, lang)


@router.message(Command("rules"))
async def cmd_rules(message: Message, lang: str, state: FSMContext) -> None:
    await state.clear()
    await _show(message, t(lang, "rules"), inline.back_menu(lang))


@router.message(Command("privacy"))
async def cmd_privacy(message: Message, lang: str, state: FSMContext) -> None:
    await state.clear()
    await _show(message, t(lang, "privacy", retention_days=get_settings().match_retention_days), inline.back_menu(lang))


@router.message(Command("menu", "cancel"))
async def cmd_menu(message: Message, lang: str, state: FSMContext, user: User | None = None) -> None:
    await state.clear()
    await show_home(message, lang, user)


@router.message(Command("today", "bugun", "jadval"))
async def cmd_today(message: Message, lang: str, session: AsyncSession, user: User | None, state: FSMContext) -> None:
    await state.clear()
    await show_today(message, lang, session, user)


@router.message(Command("week", "hafta"))
async def cmd_week(message: Message, lang: str, session: AsyncSession, user: User | None, state: FSMContext) -> None:
    await state.clear()
    await show_week(message, lang, session, user)


@router.message(Command("deadlines", "tasks", "vazifalar"))
async def cmd_deadlines(message: Message, lang: str, session: AsyncSession, user: User | None, state: FSMContext) -> None:
    await state.clear()
    await show_deadlines(message, lang, session, user)


@router.message(Command("attendance", "davomat"))
async def cmd_attendance(message: Message, lang: str, session: AsyncSession, user: User | None, state: FSMContext) -> None:
    await state.clear()
    await show_attendance(message, lang, session, user)


@router.message(Command("bonus", "quests"))
async def cmd_quests(message: Message, lang: str, session: AsyncSession, user: User | None, state: FSMContext) -> None:
    await state.clear()
    await show_quests(message, lang, session, user)


@router.message(Command("news", "yangiliklar"))
async def cmd_news(message: Message, lang: str, session: AsyncSession, state: FSMContext) -> None:
    await state.clear()
    await show_news(message, lang, session)


@router.message(Command("events", "tadbirlar"))
async def cmd_events(message: Message, lang: str, session: AsyncSession, user: User | None, state: FSMContext) -> None:
    await state.clear()
    await show_events(message, lang, session, user)


# ------------------------------------------------------------------ menu buttons

@router.callback_query(MenuCB.filter())
async def on_menu(
    callback: CallbackQuery, callback_data: MenuCB, lang: str, session: AsyncSession, user: User | None, state: FSMContext
) -> None:
    action = callback_data.action
    if action == "home":
        await state.clear()
        await show_home(callback, lang, user)
    elif action == "today":
        await show_today(callback, lang, session, user)
    elif action == "week":
        await show_week(callback, lang, session, user)
    elif action == "deadlines":
        await show_deadlines(callback, lang, session, user)
    elif action == "attendance":
        await show_attendance(callback, lang, session, user)
    elif action == "quests":
        await show_quests(callback, lang, session, user)
    elif action == "news":
        await show_news(callback, lang, session)
    elif action == "events":
        await show_events(callback, lang, session, user)
    elif action == "help":
        await show_help(callback, lang)
    elif action == "settings":
        await show_settings(callback, lang, session, user)
    elif action == "contact":
        await show_contact(callback, lang, user, state)
    elif action == "about":
        await show_about(callback, lang)
    elif action == "faq":
        await show_faq(callback, lang)
    elif action == "rules":
        await _show(callback, t(lang, "rules"), inline.back_menu(lang))
    elif action == "privacy":
        await _show(callback, t(lang, "privacy", retention_days=get_settings().match_retention_days), inline.back_menu(lang))
    elif action.startswith(("lang_", "lang:")) and user is not None:
        code = action[5:]
        if code in SUPPORTED_LANGUAGES:
            await user_service.set_language(session, user, code)
            await show_settings(callback, code, session, user)
            return
        await callback.answer()
    elif action.startswith(("notif_", "notif:")) and user is not None:
        field = NOTIFY_FIELDS.get(action[6:])
        if field is None:
            await callback.answer()
            return
        values = await user_service.get_notify_settings(session, user)
        await user_service.update_notify_settings(session, user, {field: not values.get(field, True)})
        await show_settings(callback, lang, session, user)
    else:
        await callback.answer()


# ------------------------------------------------------------------ contact the team

@router.callback_query(PlannerCB.filter(F.action == "done"))
async def on_task_done(callback: CallbackQuery, callback_data: PlannerCB, lang: str, session: AsyncSession,
                       user: User | None) -> None:
    """v22.1: "Done" under a deadline reminder (only the owner's own task)."""
    from app.services import planner_service

    task = await planner_service.done_by_owner(session, user, callback_data.item) if user is not None else None
    if task is None:
        await callback.answer(t(lang, "app_err_not_found"), show_alert=True)
        return
    await callback.answer(t(lang, "bot_task_done"))
    if callback.message is not None:
        try:
            await callback.message.edit_text(
                (callback.message.html_text or "") + "\n\n" + t(lang, "bot_task_done_line"),
                reply_markup=inline.open_app(lang, inline.app_url(_url(), "deadlines")))
        except Exception:
            pass


@router.callback_query(PlannerCB.filter(F.action == "ldone"))
async def on_list_done(callback: CallbackQuery, callback_data: PlannerCB, lang: str, session: AsyncSession,
                       user: User | None) -> None:
    """v23: "✅" in the /deadlines list - mark the task done and redraw the list."""
    from app.services import planner_service

    task = await planner_service.done_by_owner(session, user, callback_data.item) if user is not None else None
    if task is None:
        await callback.answer(t(lang, "app_err_not_found"), show_alert=True)
        return
    text, markup = await deadlines_view(session, user, lang)
    await callback.answer(t(lang, "bot_task_done"))
    try:
        await callback.message.edit_text(text, reply_markup=markup, disable_web_page_preview=True)
    except Exception:
        pass


@router.callback_query(QuestCB.filter())
async def on_quest(callback: CallbackQuery, callback_data: QuestCB, lang: str, session: AsyncSession,
                   user: User | None) -> None:
    """v23: the quest list / "check" (the bot asks Telegram itself) / mute or unmute the reminder."""
    from app.core.config import get_settings
    from app.services import quest_service

    if user is None or user.is_banned_now() or not user.is_registered:
        await callback.answer(t(lang, "bot_need_start"), show_alert=True)
        return
    action = callback_data.action
    if action in ("mute", "unmute"):
        await quest_service.set_reminders(session, user, action == "unmute")
        await callback.answer(t(lang, "bot_quests_muted" if action == "mute" else "bot_quests_unmuted"), show_alert=True)
        if callback.message is None:
            return
        markup = callback.message.reply_markup
        from_reminder = markup is not None and any(
            b.callback_data == QuestCB(action="list").pack() for row in markup.inline_keyboard for b in row)
        try:
            if from_reminder:  # the daily message: keep only "open"
                await callback.message.edit_reply_markup(reply_markup=inline.open_app(lang, inline.app_url(_url(), "quests")))
            else:
                text, markup = await quests_view(session, user, lang)
                await callback.message.edit_text(text, reply_markup=markup, disable_web_page_preview=True)
        except Exception:
            pass
        return
    if action == "check":
        try:
            result = await quest_service.claim(session, get_settings(), user, callback_data.item, None, callback.bot)
        except ServiceError as exc:
            await callback.answer(t(lang, f"app_err_{exc.code}"), show_alert=True)
            return
        if result["status"] == "approved":
            await callback.answer(t(lang, "bot_quest_won", reward=_reward_text(lang, result["rewards"])), show_alert=True)
    else:
        await callback.answer()
    text, markup = await quests_view(session, user, lang)
    try:
        await callback.message.edit_text(text, reply_markup=markup, disable_web_page_preview=True)
    except Exception:
        try:
            await callback.message.answer(text, reply_markup=markup, disable_web_page_preview=True)
        except Exception:
            pass


ATTEND_CODES = {"p": "present", "a": "absent", "e": "excused"}


@router.callback_query(AttendCB.filter())
async def on_attend(callback: CallbackQuery, callback_data: AttendCB, lang: str, session: AsyncSession,
                    user: User | None) -> None:
    """v23: mark a class from the /attendance screen, then redraw it."""
    from app.services import planner_service

    status = ATTEND_CODES.get(callback_data.s)
    if user is None or status is None:
        await callback.answer()
        return
    try:
        await planner_service.mark_attendance(session, user, {"entry_id": callback_data.entry, "day": callback_data.day,
                                                              "status": status})
    except ServiceError as exc:
        await callback.answer(t(lang, f"app_err_{exc.code}"), show_alert=True)
        return
    await callback.answer(t(lang, "bot_att_saved_" + status))
    text, markup = await attendance_view(session, user, lang)
    try:
        await callback.message.edit_text(text, reply_markup=markup, disable_web_page_preview=True)
    except Exception:
        pass


@router.callback_query(ContactCB.filter())
async def on_contact_kind(
    callback: CallbackQuery, callback_data: ContactCB, lang: str, user: User | None, state: FSMContext
) -> None:
    kind = callback_data.kind
    if kind == "cancel" or user is None:
        await state.clear()
        await show_home(callback, lang, user)  # staff keep their panel button
        return
    if kind not in TICKET_KINDS or (kind == "appeal") != user.is_banned_now():
        await callback.answer()
        return
    await state.set_state(ContactForm.text)
    await state.update_data(kind=kind)
    await _show(callback, t(lang, "bot_contact_write", kind=t(lang, f"support_kind_{kind}")), inline.contact_cancel(lang))


@router.message(StateFilter(ContactForm.text), F.text, ~F.text.startswith("/"))
async def on_contact_text(message: Message, lang: str, session: AsyncSession, user: User | None, state: FSMContext,
                          notifier=None) -> None:
    if user is None:
        await state.clear()
        return
    data = await state.get_data()
    try:
        ticket = await support_service.create_ticket(session, user, data.get("kind"), message.text, source="bot")
    except ServiceError as exc:
        key = {"support_too_short": "bot_contact_short", "support_limit": "bot_contact_limit",
               "support_open_limit": "bot_contact_open_limit"}.get(exc.code, "error_generic")
        await message.answer(t(lang, key), reply_markup=inline.contact_cancel(lang) if exc.code == "support_too_short" else None)
        if exc.code != "support_too_short":
            await state.clear()
        return
    await state.clear()
    if notifier is not None:
        notifier.support_new(ticket.id)
    await message.answer(t(lang, "bot_contact_sent", id=ticket.id), reply_markup=inline.contact_done(lang, _url()))


@router.message(StateFilter(ContactForm.text), ~F.text.startswith("/"))
async def on_contact_other(message: Message, lang: str) -> None:
    await message.answer(t(lang, "bot_contact_text_only"), reply_markup=inline.contact_cancel(lang))


# ------------------------------------------------------------------ staff answers

@router.callback_query(SupportStaffCB.filter())
async def on_staff_action(
    callback: CallbackQuery, callback_data: SupportStaffCB, lang: str, session: AsyncSession, user: User | None,
    state: FSMContext,
) -> None:
    if not is_staff(user):
        await callback.answer()
        return
    try:
        ticket = await support_service.get_ticket(session, callback_data.ticket_id)
    except ServiceError:
        await callback.answer(t(lang, "bot_support_gone"), show_alert=True)
        return
    if callback_data.action == "c":
        await support_service.close_ticket(session, callback.from_user.id, ticket.id)
        await callback.answer(t(lang, "bot_support_closed"))
        try:
            await callback.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass
        return
    if callback_data.action == "a":
        await state.set_state(StaffAnswer.text)
        await state.update_data(ticket_id=ticket.id)
        await callback.answer()
        await callback.message.answer(
            t(lang, "bot_support_answer_prompt", id=ticket.id, text=html.escape(ticket.text[:500])),
            reply_markup=inline.contact_cancel(lang),
        )
        return
    await callback.answer()


@router.message(StateFilter(StaffAnswer.text), F.text, ~F.text.startswith("/"))
async def on_staff_answer(message: Message, lang: str, session: AsyncSession, user: User | None, state: FSMContext,
                          notifier=None) -> None:
    if not is_staff(user):
        await state.clear()
        return
    data = await state.get_data()
    await state.clear()
    try:
        ticket = await support_service.answer_ticket(session, message.from_user.id, int(data.get("ticket_id", 0)), message.text)
    except ServiceError:
        await message.answer(t(lang, "bot_support_gone"))
        return
    if notifier is not None:
        notifier.support_answer(ticket.id)
    await message.answer(t(lang, "bot_support_answered", id=ticket.id))
