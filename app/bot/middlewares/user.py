"""Loads the user, keeps the bot in private chats and stops banned users."""

from __future__ import annotations

from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject

from app.bot.utils import ban_text
from app.core.config import get_settings
from app.database.repositories import user_repo
from app.localization import resolve_language
from app.services import user_service


def _is_private(event: TelegramObject) -> bool:
    if isinstance(event, Message):
        return event.chat.type == "private"
    if isinstance(event, CallbackQuery):
        return event.message is not None and event.message.chat.type == "private"
    return False


GROUP_CHATS = ("group", "supergroup")
# v8: buttons that work outside the private chat (poll votes, group reports and settings).
PUBLIC_CALLBACKS = ("ip:", "ga:r:", "gs:", "mf:")  # v24: Mafia registration / vote buttons in groups


def _is_public_event(event: TelegramObject) -> bool:
    """v8: group messages and the few buttons that live in groups / inline messages.

    They reach only the group and inline routers (group.py, inline_mode.py)."""
    if isinstance(event, Message):
        return event.chat.type in GROUP_CHATS
    if isinstance(event, CallbackQuery):
        return (event.data or "").startswith(PUBLIC_CALLBACKS)
    return False


SUPPORT_COMMANDS = {"/contact", "/support", "/report", "/cancel"}


def _is_support_event(event: TelegramObject, data: dict[str, Any]) -> bool:
    """Events that belong to the "contact the team" flow (ban appeals)."""
    if isinstance(event, CallbackQuery):
        raw = event.data or ""
        return raw.startswith("ct:") or raw == "m:contact"
    if isinstance(event, Message):
        text = (event.text or "").strip()
        if text:
            command = text.split(maxsplit=1)[0].split("@", 1)[0].lower()
            if command in SUPPORT_COMMANDS:
                return True
        state = data.get("raw_state")
        return isinstance(state, str) and state.startswith("ContactForm")
    return False


def _appeal_markup(lang: str):
    from app.bot.keyboards import inline

    return inline.appeal(lang)


class UserMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        tg_user = getattr(event, "from_user", None)
        if tg_user is None or tg_user.is_bot:
            return None
        private = _is_private(event)
        if not private and not _is_public_event(event):
            return None

        session = data["session"]
        user = await user_repo.get_by_telegram_id(session, tg_user.id)
        lang = (user.language if user and user.language else None) or resolve_language(tg_user.language_code)
        data["user"] = user
        data["lang"] = lang
        data["is_admin"] = tg_user.id in get_settings().admin_id_set
        if not private:
            # Group / inline events: no ban screen here (the private anonymous flow checks bans).
            return await handler(event, data)

        # A confirmed payment must always be recorded, even for a banned user.
        is_payment = isinstance(event, Message) and event.successful_payment is not None
        if user is not None and user.is_banned_now() and not data["is_admin"] and not is_payment:
            # v7: a banned person may still write an appeal to the team (and nothing else).
            if _is_support_event(event, data):
                return await handler(event, data)
            text = ban_text(user, lang)
            if isinstance(event, CallbackQuery):
                await event.answer(text, show_alert=True)
            else:
                await event.answer(text, reply_markup=_appeal_markup(lang))
            return None

        if user is not None:
            await user_service.touch_activity(session, user)
        return await handler(event, data)
