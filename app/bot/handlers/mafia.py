"""v24 Mafia commands and buttons (v24.2: everyone can start a game).

Groups (the bot must be a member):
  /mafia       - anyone opens the registration (again: bring the message down)
  /mafia_next  - end the current phase now / start now (who opened it, group admins)
  /mafia_stop  - cancel the game, everything is deleted (who opened it, group admins)
  /mafia_top   - the best players of this group
Buttons: join / leave / start (players) / cancel and the vote in the group, the night move in
private. Private messages to the bot from a player: the last word right after dying, or at night
a message to the mafia team mates.
Private chat: /mafia (or t.me/<bot>?start=mafia) opens the Mini App game.

Players must have started the bot (roles and night moves come in private) and be registered.
"""

from __future__ import annotations

import html
import logging
import time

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


async def _is_admin(bot: Bot, chat_id: int, telegram_id: int, user: User | None) -> bool:
    if user is not None and admin_service.can(user, get_settings(), "mafia"):
        return True
    try:
        member = await bot.get_chat_member(chat_id, telegram_id)
    except Exception:
        return False
    return member.status in ADMIN_STATUSES


async def _can_manage(bot: Bot, room, telegram_id: int, user: User | None) -> bool:
    """Who opened this game, the group's admins and the bot's admins."""
    if room is not None and room.data.get("creator_tg") == telegram_id:
        return True
    return await _is_admin(bot, room.chat_id if room is not None else 0, telegram_id, user)


def _error_text(lang: str, exc: ServiceError) -> str:
    key = f"app_err_{exc.code}"
    text = t(lang, key)
    return text if text != key else t(lang, "error_generic")


# ------------------------------------------------------------------ private

@router.message(F.chat.type == "private", Command("mafia"))
async def private_mafia(message: Message, lang: str) -> None:
    url = inline.app_url(get_settings().webapp_url, "mafia")
    await message.answer(t(lang, "mafia_private"), reply_markup=inline.open_app(lang, url))


async def _game_text(message: Message, hub=None, user: User | None = None) -> bool:
    """Filter: a private text from a player of a running group game who may say something now."""
    engine = _engine(hub)
    if engine is None or user is None or not message.text or message.text.startswith("/"):
        return False
    room = engine.room_of_user(user.id)
    if room is None or room.chat_id is None or room.status != "running":
        return False
    me = room.game.by_uid(user.id)
    if me is None:
        return False
    if not me.alive:  # only right after dying (the last word); otherwise the bot works as usual
        return room.last_words.get(user.id, 0) > time.time()
    from app.services import mafia_game as rules

    return (room.game.phase == rules.NIGHT and me.team == rules.MAFIA
            and len(room.game.alive_with(*rules.MAFIA_TEAM)) > 1)


@router.message(F.chat.type == "private", F.text, _game_text)
async def private_game_text(message: Message, lang: str, user: User | None = None, hub=None) -> None:
    engine = _engine(hub)
    try:
        kind = await engine.group_text(user.id, message.text)
    except ServiceError as exc:
        await message.answer(_error_text(lang, exc))
        return
    if kind == "last":
        await message.answer(t(lang, "mafia_g_last_word_sent"))
    elif kind == "mafia":
        await message.answer(t(lang, "mafia_g_relay_ok"))
    else:
        await message.answer(t(lang, "mafia_g_dm_hint"))


# ------------------------------------------------------------------ group commands

@router.message(GROUPS, Command("mafia"))
async def group_mafia(message: Message, session: AsyncSession, bot: Bot, user: User | None = None, hub=None) -> None:
    from app.bot.mafia_group import GroupFront

    engine = _engine(hub)
    if engine is None or message.from_user is None:
        return
    lang = await _group_lang(session, message)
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
async def group_mafia_manage(message: Message, session: AsyncSession, bot: Bot, user: User | None = None, hub=None) -> None:
    engine = _engine(hub)
    if engine is None or message.from_user is None:
        return
    lang = await _group_lang(session, message)
    key = room_of_chat(message.chat.id)
    room = engine.room(key)
    if room is None or not room.live:
        await message.answer(t(lang, "app_err_mafia_no_game"))
        return
    if not await _can_manage(bot, room, message.from_user.id, user):
        await message.answer(t(lang, "mafia_g_manage_only"))
        return
    command = (message.text or "").split(maxsplit=1)[0].split("@", 1)[0].lower()
    try:
        if command == "/mafia_stop":
            await engine.cancel(key)
        else:
            await engine.next_phase(key)
    except ServiceError as exc:
        await message.answer(_error_text(lang, exc))


@router.message(GROUPS, Command("mafia_top"))
async def group_mafia_top(message: Message, session: AsyncSession, hub=None) -> None:
    engine = _engine(hub)
    if engine is None:
        return
    lang = await _group_lang(session, message)
    top = await engine.top(session, chat_id=message.chat.id)
    if not top["items"]:
        await message.answer(t(lang, "mafia_g_top_empty"))
        return
    medals = ("🥇", "🥈", "🥉")
    lines = [t(lang, "mafia_g_top_title"), ""]
    for x in top["items"]:
        place = medals[x["place"] - 1] if x["place"] <= 3 else f"{x['place']}."
        lines.append(t(lang, "mafia_g_top_row", place=place, name=html.escape(x["name"] or "—"), n=x["wins"]))
    await message.answer("\n".join(lines))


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
        if action == "c":
            if not await _can_manage(bot, room, callback.from_user.id, user):
                await callback.answer(t(glang, "mafia_g_manage_only"), show_alert=True)
                return
            await engine.cancel(room.key)
            await callback.answer()
            return
        if action == "s":
            # v24.2: any player starts it (or who opened it / the admins)
            playing = user is not None and room.game.by_uid(user.id) is not None
            if not playing and not await _can_manage(bot, room, callback.from_user.id, user):
                await callback.answer(t(glang, "mafia_g_start_players"), show_alert=True)
                return
            await engine.start(room.key)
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
            await engine.act(room.key, user.id, callback_data.seat)
            await callback.answer(t(lang, "mafia_g_saved_move"))
        elif action == "v":
            await engine.vote(room.key, user.id, callback_data.seat)
            await callback.answer(t(glang, "mafia_g_voted"))
        else:
            await callback.answer()
    except ServiceError as exc:
        await callback.answer(_error_text(lang if action == "a" else glang, exc), show_alert=True)
