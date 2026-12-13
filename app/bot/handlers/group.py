"""v8: the bot in Telegram groups and the private "write anonymously to the group" flow.

Group commands (they also show in the group's "/" menu):
  /anon  - a button that opens the bot in private to write an anonymous message
  /poll  - "/poll Question? | A | B" sends an anonymous poll
  /top   - the most popular posts of the week from the app
  /kiut  - settings for group admins (anonymous messages on/off, language)
Everything else said in the group is ignored (privacy mode: the bot only sees commands).
"""

from __future__ import annotations

import html
import logging

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, ChatMemberUpdated, Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.keyboards import inline
from app.bot.keyboards.callbacks import GroupAnonCB, GroupSettingsCB, InlinePollCB  # noqa: F401
from app.core.config import get_settings
from app.database.models import BotGroup, User
from app.localization import resolve_language, t
from app.services import billing_service, content_service, group_service, inline_poll_service, user_service
from app.services.errors import ServiceError

logger = logging.getLogger(__name__)
router = Router(name="group")

GROUPS = F.chat.type.in_(set(group_service.GROUP_TYPES))
ADMIN_STATUSES = ("creator", "administrator")


class GroupAnonForm(StatesGroup):
    text = State()


def _bot_username() -> str:
    return get_settings().bot_username


async def _group_of(message: Message, session: AsyncSession, lang: str | None = None) -> BotGroup:
    group, _ = await group_service.ensure(
        session, message.chat.id, message.chat.title, language=lang,
        added_by=message.from_user.id if message.from_user else None,
    )
    return group


# ------------------------------------------------------------------ joining / leaving

@router.my_chat_member()
async def on_bot_member(update: ChatMemberUpdated, session: AsyncSession, bot: Bot) -> None:
    chat = update.chat
    status = update.new_chat_member.status
    if chat.type == "private":
        # The person blocked / unblocked the bot.
        if status == "kicked":
            from app.database.repositories import user_repo

            person = await user_repo.get_by_telegram_id(session, chat.id)
            if person is not None:
                await user_service.mark_bot_blocked(session, person.id)
        return
    if chat.type not in group_service.GROUP_TYPES:
        return  # channels are set up by hand (CHANNEL_ID)
    if status in ("member", "administrator"):
        lang = resolve_language(update.from_user.language_code if update.from_user else None)
        group, newly = await group_service.ensure(session, chat.id, chat.title, language=lang,
                                                  added_by=update.from_user.id if update.from_user else None)
        if newly:
            try:
                await bot.send_message(chat.id, t(group.language, "group_welcome"),
                                       reply_markup=inline.group_welcome(group.language, _bot_username(), group.token))
            except Exception as exc:
                logger.warning("group welcome failed: %s", exc)
    elif status in ("left", "kicked"):
        await group_service.deactivate(session, chat.id)


@router.message(GROUPS, F.migrate_to_chat_id)
async def on_migrate(message: Message, session: AsyncSession) -> None:
    await group_service.migrate(session, message.chat.id, message.migrate_to_chat_id)


# ------------------------------------------------------------------ group commands

@router.message(GROUPS, Command("start", "help"))
async def group_help(message: Message, session: AsyncSession) -> None:
    group = await _group_of(message, session)
    await message.answer(t(group.language, "group_help"),
                         reply_markup=inline.group_welcome(group.language, _bot_username(), group.token, group.anon_enabled))


@router.message(GROUPS, Command("anon"))
async def group_anon(message: Message, session: AsyncSession) -> None:
    group = await _group_of(message, session)
    if not group.anon_enabled:
        await message.answer(t(group.language, "group_anon_disabled"))
        return
    await message.answer(t(group.language, "group_anon_invite"),
                         reply_markup=inline.group_welcome(group.language, _bot_username(), group.token))


@router.message(GROUPS, Command("poll"))
async def group_poll(message: Message, session: AsyncSession) -> None:
    group = await _group_of(message, session)
    lang = group.language
    text = (message.text or "").split(maxsplit=1)
    raw = text[1] if len(text) > 1 else ""
    parsed = inline_poll_service.parse(raw)
    if parsed is None:
        question = inline_poll_service.question_only(raw)
        if question is None:
            await message.answer(t(lang, "group_poll_usage"))
            return
        parsed = (question, inline_poll_service.default_options(lang))
    poll = await inline_poll_service.draft(session, message.from_user.id, lang, *parsed)
    await message.answer(inline_poll_service.render(poll), reply_markup=await poll_markup(session, poll))


@router.message(GROUPS, Command("top"))
async def group_top(message: Message, session: AsyncSession) -> None:
    group = await _group_of(message, session)
    lang = group.language
    posts = await top_posts(session, limit=3)
    if not posts:
        await message.answer(t(lang, "group_top_empty"), reply_markup=inline.group_welcome(lang, _bot_username(), group.token, False))
        return
    lines = [t(lang, "group_top_title"), ""]
    for i, post in enumerate(posts, 1):
        body = post.text if len(post.text) <= 220 else post.text[:219] + "…"
        lines.append(f"<b>{i}.</b> {html.escape(body)}\n❤️ {post.likes_count} · 💬 {post.comments_count}\n")
    await message.answer("\n".join(lines), reply_markup=inline.group_welcome(lang, _bot_username(), group.token, False),
                         disable_web_page_preview=True)


async def _is_group_admin(bot: Bot, chat_id: int, user_id: int) -> bool:
    try:
        member = await bot.get_chat_member(chat_id, user_id)
    except Exception:
        return False
    return member.status in ADMIN_STATUSES


@router.message(GROUPS, Command("kiut", "settings"))
async def group_settings(message: Message, session: AsyncSession, bot: Bot) -> None:
    group = await _group_of(message, session)
    lang = group.language
    if not await _is_group_admin(bot, message.chat.id, message.from_user.id):
        await message.answer(t(lang, "group_admins_only"))
        return
    await message.answer(t(lang, "group_settings", title=html.escape(group.title or "—")),
                         reply_markup=inline.group_settings(lang, group.anon_enabled, group.language))


@router.callback_query(GroupSettingsCB.filter())
async def on_group_settings(callback: CallbackQuery, callback_data: GroupSettingsCB, session: AsyncSession, bot: Bot) -> None:
    if callback.message is None or callback.message.chat.type not in group_service.GROUP_TYPES:
        await callback.answer()
        return
    group = await group_service.by_chat(session, callback.message.chat.id)
    lang = group.language if group else "uz"
    if group is None or not await _is_group_admin(bot, callback.message.chat.id, callback.from_user.id):
        await callback.answer(t(lang, "group_admins_only"), show_alert=True)
        return
    action = callback_data.action
    if action == "close":
        await callback.answer()
        try:
            await callback.message.delete()
        except Exception:
            await callback.message.edit_reply_markup(reply_markup=None)
        return
    if action in ("anon_on", "anon_off"):
        await group_service.set_option(session, group, anon=action == "anon_on")
    elif action.startswith("lang_"):
        await group_service.set_option(session, group, language=action[5:])
    lang = group.language
    await callback.answer(t(lang, "group_settings_saved"))
    try:
        await callback.message.edit_text(t(lang, "group_settings", title=html.escape(group.title or "—")),
                                         reply_markup=inline.group_settings(lang, group.anon_enabled, group.language))
    except TelegramBadRequest:
        pass


@router.callback_query(GroupAnonCB.filter(F.action == "r"))
async def on_anon_report(callback: CallbackQuery, callback_data: GroupAnonCB, session: AsyncSession, bot: Bot,
                         notifier=None) -> None:
    lang = resolve_language(callback.from_user.language_code)
    if not callback_data.value.isdigit():
        await callback.answer()
        return
    msg, status = await group_service.report(session, int(callback_data.value), callback.from_user.id)
    if status == group_service.REPORT_DUPLICATE:
        await callback.answer(t(lang, "group_report_duplicate"), show_alert=True)
        return
    if status == group_service.REPORT_GONE or msg is None:
        await callback.answer(t(lang, "group_report_gone"))
        return
    await callback.answer(t(lang, "group_report_sent"), show_alert=True)
    if status != group_service.REPORT_HIDDEN:
        return
    group = await session.get(BotGroup, msg.group_id)
    glang = group.language if group else "uz"
    if callback.message is not None:
        try:
            await callback.message.delete()
        except Exception:
            try:
                await callback.message.edit_text(t(glang, "group_anon_hidden"), reply_markup=None)
            except Exception:
                pass
    if notifier is not None:
        notifier.staff_text("admin_group_anon_hidden", group=html.escape(group.title if group else "?"),
                            author=msg.author_id or "-", text=html.escape(msg.text[:1500]))


# Everything else said in a group (privacy mode: only commands reach the bot) is ignored here,
# so the private-chat menu never answers inside a group.
@router.message(GROUPS)
async def group_ignore(message: Message) -> None:
    return None


# ------------------------------------------------------------------ shared helpers

async def top_posts(session: AsyncSession, limit: int = 3):
    from datetime import timedelta

    from sqlalchemy import select

    from app.database.base import utcnow
    from app.database.models import STATUS_APPROVED, Post

    score = Post.likes_count + Post.comments_count * 2
    for days in (7, 30):
        rows = list((await session.execute(
            select(Post).where(Post.status == STATUS_APPROVED, Post.published_at >= utcnow() - timedelta(days=days),
                               score > 0, Post.section.is_distinct_from("teachers"))
            .order_by(score.desc(), Post.published_at.desc()).limit(limit)
        )).scalars())
        if rows:
            return rows
    return []


async def poll_markup(session: AsyncSession, poll):
    """Option buttons + "make your own" (opens the bot with the creator's invite code)."""
    from app.database.repositories import user_repo

    creator = await user_repo.get_by_telegram_id(session, poll.creator_tg)
    payload = f"ref_{creator.referral_code}" if creator is not None else "poll"
    link = inline.bot_link(_bot_username(), payload)
    return inline.poll_keyboard(poll.language, poll.token, inline_poll_service.options_of(poll),
                                inline_poll_service.counts_of(poll), link)


# ------------------------------------------------------------------ private: write to a group anonymously

async def start_anon(message: Message, state: FSMContext, session: AsyncSession, user: User, token: str, lang: str) -> None:
    """`/start ga_<token>` from the group button."""
    await state.clear()
    group = await group_service.by_token(session, token)
    if group is None or not group.active:
        await message.answer(t(lang, "bot_group_gone"))
        return
    if not group.anon_enabled:
        await message.answer(t(lang, "bot_group_anon_off"))
        return
    if user.terms_accepted_at is None:
        await message.answer(t(lang, "bot_group_rules", title=html.escape(group.title or "—")),
                             reply_markup=inline.anon_accept(lang, token))
        return
    await _ask_text(message, state, group, lang)


async def _ask_text(target: Message, state: FSMContext, group: BotGroup, lang: str) -> None:
    await state.set_state(GroupAnonForm.text)
    await state.update_data(group_token=group.token)
    await target.answer(t(lang, "bot_group_write", title=html.escape(group.title or "—"),
                          limit=get_settings().group_anon_daily_limit),
                        reply_markup=inline.anon_cancel(lang))


@router.callback_query(GroupAnonCB.filter(F.action.in_({"accept", "again", "cancel"})))
async def on_anon_button(callback: CallbackQuery, callback_data: GroupAnonCB, session: AsyncSession, lang: str,
                         user: User | None, state: FSMContext, notifier=None) -> None:
    if callback.message is None:
        await callback.answer()
        return
    if callback_data.action == "cancel":
        await state.clear()
        await callback.answer()
        await callback.message.edit_text(t(lang, "bot_group_cancelled"))
        return
    if user is None:
        await callback.answer()
        return
    group = await group_service.by_token(session, callback_data.value)
    if group is None or not group.active:
        await callback.answer(t(lang, "bot_group_gone"), show_alert=True)
        return
    if callback_data.action == "accept" and user.terms_accepted_at is None:
        if user.language is None:
            await user_service.set_language(session, user, lang)
        await user_service.accept_terms(session, user)
        days = await billing_service.grant_welcome(session, get_settings(), user)
        if days and notifier is not None:
            notifier.user(user.id, "notify_welcome_premium", force=True, days=days)
        from app.services import rewards_service

        qualified = await rewards_service.qualify_referral(session, get_settings(), user)
        if qualified is not None and notifier is not None:
            notifier.user(qualified.referrer.id, "notify_referral", points=qualified.points)
            for friends, gift_days in qualified.milestones or []:
                notifier.user(qualified.referrer.id, "notify_referral_milestone", force=True,
                              friends=friends, days=gift_days)
    await callback.answer()
    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    await _ask_text(callback.message, state, group, lang)


@router.message(StateFilter(GroupAnonForm.text), F.chat.type == "private", F.text, ~F.text.startswith("/"))
async def on_anon_text(message: Message, session: AsyncSession, lang: str, user: User | None, state: FSMContext,
                       bot: Bot) -> None:
    data = await state.get_data()
    group = await group_service.by_token(session, str(data.get("group_token", "")))
    if user is None or group is None:
        await state.clear()
        await message.answer(t(lang, "bot_group_gone"))
        return
    try:
        msg = await group_service.create_anon(session, get_settings(), user, group, message.text)
    except ServiceError as exc:
        key = {
            "too_short": "bot_group_short", "too_long": "bot_group_long", "links_blocked": "bot_group_links",
            "daily_limit": "bot_group_limit", "anon_off": "bot_group_anon_off", "group_gone": "bot_group_gone",
            "banned": "bot_group_banned",
        }.get(exc.code, "error_generic")
        keep = exc.code in ("too_short", "too_long", "links_blocked")
        if not keep:
            await state.clear()
        await message.answer(t(lang, key, limit=get_settings().group_anon_daily_limit),
                             reply_markup=inline.anon_cancel(lang) if keep else None)
        return
    glang = group.language
    try:
        sent = await bot.send_message(
            group.chat_id, t(glang, "group_anon_post", text=html.escape(msg.text)),
            reply_markup=inline.group_anon_post(glang, _bot_username(), group.token, msg.id),
            disable_web_page_preview=True,
        )
    except (TelegramForbiddenError, TelegramBadRequest) as exc:
        logger.warning("group anon post failed for group id=%s: %s", group.id, exc)
        await group_service.drop(session, msg)
        if isinstance(exc, TelegramForbiddenError):
            await group_service.deactivate(session, group.chat_id)
        await state.clear()
        await message.answer(t(lang, "bot_group_failed"))
        return
    await group_service.set_message_id(session, msg, sent.message_id)
    await state.clear()
    await message.answer(t(lang, "bot_group_sent", title=html.escape(group.title or "—")),
                         reply_markup=inline.anon_again(lang, group.token, get_settings().webapp_url))


@router.message(StateFilter(GroupAnonForm.text), F.chat.type == "private", ~F.text.startswith("/"))
async def on_anon_other(message: Message, lang: str) -> None:
    await message.answer(t(lang, "bot_group_text_only"), reply_markup=inline.anon_cancel(lang))


_ = (content_service, InlinePollCB)
