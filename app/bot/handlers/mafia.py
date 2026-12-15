"""v24 Mafia commands and buttons.

Groups (the bot must be a member; group admins run the game):
  /mafia       - open the registration (again: bring the message down)
  /mafia_next  - end the current phase now
  /mafia_stop  - cancel the game (everything is deleted)
Buttons: join / leave / start / cancel and the vote in the group, the night move in private.
Private chat: /mafia opens the Mini App game.

Players must have started the bot (roles and night moves come in private) and be registered.
"""

from __future__ import annotations

import logging

from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.keyboards import inline
from app.bot.keyboards.callbacks import MafiaCB
from app.core.config import get_settings
from app.database.models import User
from app.localization import t
from app.services import admin_service, group_service
from app.services.errors import ServiceError
from app.services.mafia_service import GROUP_DEFAULTS, room_of_chat

logger = logging.getLogger(__name__)
router = Router(name="mafia")

GROUPS = F.chat.type.in_(set(group_service.GROUP_TYPES))
ADMIN_STATUSES = ("creator", "administrator")


def _engine(hub):
    return getattr(hub, "mafia", None) if hub is not None else None


async def _group_lang(session: AsyncSession, message: Message) -> str:
    group, _ = await group_service.ensure(session, message.chat.id, message.chat.title,
                                          added_by=message.from_user.id if message.from_user else None)
    return group.language


async def _can_host(bot: Bot, chat_id: int, telegram_id: int, user: User | None) -> bool:
    if user is not None and admin_service.can(user, get_settings(), "mafia"):
        return True
    try:
        member = await bot.get_chat_member(chat_id, telegram_id)
    except Exception:
        return False
    return member.status in ADMIN_STATUSES


def _error_text(lang: str, exc: ServiceError) -> str:
    key = f"app_err_{exc.code}"
    text = t(lang, key)
    return text if text != key else t(lang, "error_generic")


# ------------------------------------------------------------------ private

@router.message(F.chat.type == "private", Command("mafia"))
async def private_mafia(message: Message, lang: str) -> None:
    url = inline.app_url(get_settings().webapp_url, "mafia")
    await message.answer(t(lang, "mafia_private"), reply_markup=inline.open_app(lang, url))


# ------------------------------------------------------------------ group commands

@router.message(GROUPS, Command("mafia"))
async def group_mafia(message: Message, session: AsyncSession, bot: Bot, user: User | None = None, hub=None) -> None:
    from app.bot.mafia_group import GroupFront

    engine = _engine(hub)
    if engine is None or message.from_user is None:
        return
    lang = await _group_lang(session, message)
    if not await _can_host(bot, message.chat.id, message.from_user.id, user):
        await message.answer(t(lang, "mafia_g_admins_only"))
        return
    key = room_of_chat(message.chat.id)
    room = engine.room(key)
    if room is not None and room.live:
        await room.front.repost(room)
        return
    settings = get_settings()
    front = GroupFront(engine, bot, message.chat.id, lang, settings.bot_username)
    cfg = dict(GROUP_DEFAULTS, title=(message.chat.title or "")[:80], reward_points=0, reward_premium_days=0,
               reward_gift="", play_points=0, announce=False)
    try:
        await engine.create(key, cfg, chat_id=message.chat.id, front=front, creator_tg=message.from_user.id)
    except ServiceError as exc:
        await message.answer(_error_text(lang, exc))


@router.message(GROUPS, Command("mafia_next", "mafia_stop"))
async def group_mafia_host(message: Message, session: AsyncSession, bot: Bot, user: User | None = None, hub=None) -> None:
    engine = _engine(hub)
    if engine is None or message.from_user is None:
        return
    lang = await _group_lang(session, message)
    if not await _can_host(bot, message.chat.id, message.from_user.id, user):
        await message.answer(t(lang, "mafia_g_admins_only"))
        return
    key = room_of_chat(message.chat.id)
    command = (message.text or "").split(maxsplit=1)[0].split("@", 1)[0].lower()
    try:
        if command == "/mafia_stop":
            await engine.cancel(key)
        else:
            await engine.next_phase(key)
    except ServiceError as exc:
        await message.answer(_error_text(lang, exc))


# ------------------------------------------------------------------ buttons

@router.callback_query(MafiaCB.filter())
async def on_mafia_button(callback: CallbackQuery, callback_data: MafiaCB, bot: Bot, lang: str,
                          user: User | None = None, hub=None) -> None:
    engine = _engine(hub)
    room = None
    if engine is not None:
        room = next((r for r in engine.rooms.values() if r.game_id == callback_data.game), None)
    if room is None or room.chat_id is None:
        await callback.answer(t(lang, "mafia_g_old"), show_alert=True)
        return
    front = room.front
    glang = getattr(front, "lang", lang)
    action = callback_data.action
    try:
        if action in ("s", "c"):
            if not await _can_host(bot, room.chat_id, callback.from_user.id, user):
                await callback.answer(t(glang, "mafia_g_admins_only"), show_alert=True)
                return
            if action == "s":
                await engine.start(room.key)
            else:
                await engine.cancel(room.key)
            await callback.answer()
            return
        if user is None or not user.is_registered or user.is_banned_now():
            await callback.answer(t(glang, "mafia_g_need_bot"), show_alert=True)
            return
        if action == "j":
            if room.game.by_uid(user.id) is not None:
                await callback.answer(t(glang, "app_err_mafia_joined"), show_alert=False)
                return
            if not await front.hello(callback.from_user.id, user.language or glang):
                await callback.answer(t(glang, "mafia_g_need_bot"), show_alert=True)
                return
            front.register(user.id, callback.from_user.id, user.language)
            name = " ".join(p for p in (callback.from_user.first_name, callback.from_user.last_name) if p)
            await engine.join(room.key, user, name or (callback.from_user.username or ""))
            await callback.answer(t(glang, "mafia_g_you_joined"))
        elif action == "l":
            await engine.leave(room.key, user.id)
            await callback.answer(t(glang, "mafia_g_you_left"))
        elif action == "a":
            result = await engine.act(room.key, user.id, callback_data.seat)
            await callback.answer(t(lang, "mafia_g_saved_move") if "check" not in result else "")
        elif action == "v":
            await engine.vote(room.key, user.id, callback_data.seat)
            await callback.answer(t(glang, "mafia_g_voted"))
        else:
            await callback.answer()
    except ServiceError as exc:
        await callback.answer(_error_text(lang if action == "a" else glang, exc), show_alert=True)
