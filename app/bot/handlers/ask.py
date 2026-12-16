"""v24.1 anonymous questions in the bot (an NGL-style inbox that brings new people).

/start q_<token>  - someone opened a student's link: write an anonymous question
/ask (/savol)     - my link: share it in a story, see how many questions came
Buttons: after sending -> "get your own link"; for the owner -> answer / block / report.
The writer is anonymous for the owner; moderators can see who wrote a reported question.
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
from app.bot.keyboards.callbacks import AskCB
from app.core.config import get_settings
from app.database.models import User
from app.localization import t
from app.services import ask_service
from app.services.errors import ServiceError

logger = logging.getLogger(__name__)
router = Router(name="ask")
PRIVATE = F.chat.type == "private"


class AskForm(StatesGroup):
    text = State()  # writing a question to someone (data: ask_token)
    answer = State()  # the owner writes an answer (data: ask_id)


def _err(lang: str, exc: ServiceError) -> str:
    key = f"app_err_{exc.code}"
    text = t(lang, key)
    return text if text != key else t(lang, "error_generic")


async def show_mine(message: Message, session: AsyncSession, user: User, lang: str, intro: str = "ask_mine") -> None:
    settings = get_settings()
    link = await ask_service.link_of(session, user)
    url = ask_service.bot_link(settings, link.token)
    new = await ask_service.new_count(session, user.id)
    text = t(lang, intro, link=url, received=link.received, joined=link.joined, new=new)
    if not link.enabled:
        text += "\n\n" + t(lang, "ask_is_off")
    await message.answer(text, reply_markup=inline.ask_mine(lang, settings.webapp_url, url), disable_web_page_preview=True)


async def _prompt(message: Message, state: FSMContext, session: AsyncSession, link, lang: str) -> None:
    name = await ask_service.owner_name(session, link.user_id)
    await state.set_state(AskForm.text)
    await state.update_data(ask_token=link.token)
    await message.answer(t(lang, "ask_prompt", name=html.escape(name) if name else t(lang, "ask_someone")),
                         reply_markup=inline.ask_cancel(lang))


async def start_ask(message: Message, state: FSMContext, session: AsyncSession, user: User, token: str, lang: str) -> None:
    """/start q_<token> (called from start.py)."""
    link = await ask_service.by_token(session, token)
    if link is None or not link.enabled:
        await message.answer(t(lang, "ask_link_off"), reply_markup=inline.main_menu(lang, get_settings().webapp_url))
        return
    if link.user_id == user.id:
        await show_mine(message, session, user, lang, "ask_own_link")
        return
    await _prompt(message, state, session, link, lang)


@router.message(PRIVATE, Command("ask", "savol", "link", "havola"))
async def cmd_ask(message: Message, session: AsyncSession, lang: str, state: FSMContext, user: User | None = None) -> None:
    await state.clear()
    if user is None:
        return
    await show_mine(message, session, user, lang)


@router.message(StateFilter(AskForm.text), PRIVATE, F.text, ~F.text.startswith("/"))
async def on_question(message: Message, session: AsyncSession, lang: str, state: FSMContext,
                      user: User | None = None, notifier=None) -> None:
    if user is None:
        return
    token = (await state.get_data()).get("ask_token", "")
    try:
        msg, link = await ask_service.send(session, get_settings(), user, token, message.text)
    except ServiceError as exc:
        await message.answer(_err(lang, exc))
        if exc.code in ("ask_off", "ask_self", "ask_blocked", "ask_limit"):
            await state.clear()
        return
    await state.clear()
    await message.answer(t(lang, "ask_sent"), reply_markup=inline.ask_after_send(lang, link.token))
    if notifier is not None:
        notifier.user(link.user_id, "notify_ask_new", kind="comments", text=html.escape(msg.text), ask_id=msg.id)


@router.message(StateFilter(AskForm.text), PRIVATE, ~F.text.startswith("/"))  # commands still work
async def on_question_other(message: Message, lang: str) -> None:
    await message.answer(t(lang, "ask_text_only"), reply_markup=inline.ask_cancel(lang))


@router.message(StateFilter(AskForm.answer), PRIVATE, F.text, ~F.text.startswith("/"))
async def on_answer(message: Message, session: AsyncSession, lang: str, state: FSMContext,
                    user: User | None = None, notifier=None) -> None:
    if user is None:
        return
    ask_id = (await state.get_data()).get("ask_id", 0)
    try:
        msg = await ask_service.answer(session, user, int(ask_id or 0), message.text)
    except ServiceError as exc:
        await message.answer(_err(lang, exc))
        if exc.code != "too_long":
            await state.clear()
        return
    await state.clear()
    await message.answer(t(lang, "ask_answer_sent"))
    if notifier is not None and msg.sender_id is not None:
        notifier.user(msg.sender_id, "notify_ask_answer", kind="comments", force=True,
                      question=html.escape(msg.text), answer=html.escape(msg.answer), ask_answer=True)


@router.message(StateFilter(AskForm.answer), PRIVATE, ~F.text.startswith("/"))
async def on_answer_other(message: Message, lang: str) -> None:
    await message.answer(t(lang, "ask_text_only"), reply_markup=inline.ask_cancel(lang))


@router.callback_query(AskCB.filter())
async def on_ask_button(callback: CallbackQuery, callback_data: AskCB, session: AsyncSession, lang: str,
                        state: FSMContext, user: User | None = None, notifier=None) -> None:
    if user is None or callback.message is None:
        await callback.answer()
        return
    action = callback_data.action
    try:
        if action == "mine":
            await state.clear()
            await callback.answer()
            await show_mine(callback.message, session, user, lang)
        elif action == "again":
            link = await ask_service.by_token(session, callback_data.token)
            await callback.answer()
            if link is None or not link.enabled or link.user_id == user.id:
                await callback.message.answer(t(lang, "ask_link_off"))
                return
            await _prompt(callback.message, state, session, link, lang)
        elif action == "cancel":
            await state.clear()
            await callback.answer()
            await callback.message.edit_text(t(lang, "ask_cancelled"))
        elif action == "reply":
            msg = await ask_service._own(session, user, callback_data.item)
            if msg.status == "answered":
                await callback.answer(t(lang, "app_err_ask_answered"), show_alert=True)
                return
            await state.set_state(AskForm.answer)
            await state.update_data(ask_id=msg.id)
            await callback.answer()
            await callback.message.answer(t(lang, "ask_answer_prompt", text=html.escape(msg.text)), reply_markup=inline.ask_cancel(lang))
        elif action == "block":
            await ask_service.block(session, user, callback_data.item)
            await callback.answer(t(lang, "ask_blocked_ok"), show_alert=True)
            await callback.message.edit_reply_markup(reply_markup=None)
        elif action == "report":
            msg = await ask_service.report(session, user, callback_data.item)
            staff_text = getattr(notifier, "staff_text", None)
            if staff_text is not None:
                staff_text("admin_ask_report", id=msg.id, owner=user.id, sender=msg.sender_id or "—", text=html.escape(msg.text))
            await callback.answer(t(lang, "ask_reported_ok"), show_alert=True)
            await callback.message.edit_reply_markup(reply_markup=None)
        else:
            await callback.answer()
    except ServiceError as exc:
        await callback.answer(_err(lang, exc), show_alert=True)
