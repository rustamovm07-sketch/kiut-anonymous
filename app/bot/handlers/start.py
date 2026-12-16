"""The bot is only the entrance: /start creates the user and opens the Mini App."""

from __future__ import annotations

from aiogram import Router
from aiogram.filters import CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import Message, ReplyKeyboardRemove
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.keyboards import inline
from app.core.config import get_settings
from app.database.models import User
from app.localization import t
from app.services import user_service

router = Router(name="start")


def _profile_link_id(payload: str | None) -> int | None:
    """`/start p123` comes from a shared profile link (v5): open the app on that profile."""
    if payload and payload.startswith("p") and payload[1:].isdigit() and len(payload) <= 12:
        return int(payload[1:])
    return None


async def _send_open_app(message: Message, lang: str, text_key: str, person_id: int | None = None) -> None:
    url = get_settings().webapp_url
    if url and person_id is not None:
        url = f"{url}{'&' if '?' in url else '?'}p={person_id}"
    markup = inline.open_app(lang, url)
    if markup is None:
        await message.answer(t(lang, "app_not_configured"))
        return
    await message.answer(t(lang, text_key), reply_markup=markup)


@router.message(CommandStart())
async def cmd_start(
    message: Message, command: CommandObject, session: AsyncSession, lang: str, state: FSMContext
) -> None:
    await state.clear()
    tg = message.from_user
    payload = (command.args or "")[:64] or None
    user, _ = await user_service.get_or_create(
        session,
        tg.id,
        tg.username,
        payload,
        first_name=tg.first_name,
        last_name=tg.last_name,
        language=tg.language_code,
        is_premium=bool(tg.is_premium) if tg.is_premium is not None else None,
        sync_names=True,
    )
    if user.language is None:
        # v22 (audit): start in the person's Telegram language (uz / ru / en; unknown -> English),
        # not always English - most KIUT students use Uzbek or Russian. Changeable in Settings.
        await user_service.set_language(session, user, user_service.start_language(tg.language_code))
    lang = user.language
    # Remove the old reply keyboard from earlier versions of the bot.
    cleanup = await message.answer("KIUT Anonymous", reply_markup=ReplyKeyboardRemove())
    try:
        await cleanup.delete()
    except Exception:
        pass
    if payload == "mafia":
        # v24.2: "play Mafia with me" links -> straight into the game page
        url = get_settings().webapp_url
        await message.answer(t(lang, "mafia_private"), reply_markup=inline.open_app(lang, inline.app_url(url, "mafia")))
        return
    if payload and payload.startswith("q_"):
        # v24.1: someone's "anonymous questions" link
        from app.bot.handlers.ask import start_ask

        await start_ask(message, state, session, user, payload[2:], lang)
        return
    if payload and payload.startswith("ga_"):
        # v8: "write anonymously to the group" button from a group chat.
        from app.bot.handlers.group import start_anon

        await start_anon(message, state, session, user, payload[3:], lang)
        return
    if payload and payload.startswith("tt_"):
        # v22.1: a classmate's timetable link -> open the app on the import screen
        from app.services.planner_service import normalize_code

        code = normalize_code(payload[3:])
        url = get_settings().webapp_url
        if code and url:
            await message.answer(t(lang, "bot_tt_shared"),
                                 reply_markup=inline.open_app(lang, f"{url}{'&' if '?' in url else '?'}tt={code}"))
            return
    person_id = _profile_link_id(payload)
    if person_id is not None:
        await _send_open_app(message, lang, "bot_welcome", person_id)
        return
    # v22: welcome with the home menu (app, today, campus, help...; staff also get their panel).
    from app.bot.handlers.menu import is_panel_staff

    await message.answer(t(lang, "bot_welcome"),
                         reply_markup=inline.main_menu(lang, get_settings().webapp_url, staff=is_panel_staff(user)))


@router.message()
async def any_message(message: Message, lang: str, user: User | None) -> None:
    from app.bot.handlers.menu import is_panel_staff

    await message.answer(t(lang, "bot_open_hint"),
                         reply_markup=inline.main_menu(lang, get_settings().webapp_url, staff=is_panel_staff(user)))
