"""v8 inline mode: type @bot in any Telegram chat.

* empty query  -> an invite card (with the person's referral link) and the week's top posts;
* "Question? | A | B" -> an anonymous poll (the sender is visible as usual in Telegram,
  the votes are not);
* any other text -> a yes / no / not sure poll with that question.

Inline mode must be switched on once in @BotFather (/setinline), see README.
"""

from __future__ import annotations

import html
import logging

from aiogram import Bot, Router
from aiogram.exceptions import TelegramBadRequest, TelegramRetryAfter
from aiogram.types import (
    CallbackQuery,
    InlineQuery,
    InlineQueryResultArticle,
    InlineQueryResultsButton,
    InputTextMessageContent,
    LinkPreviewOptions,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.handlers.group import poll_markup, top_posts
from app.bot.keyboards import inline
from app.bot.keyboards.callbacks import InlinePollCB
from app.core.config import get_settings
from app.database.repositories import user_repo
from app.localization import resolve_language, t
from app.services import inline_poll_service

logger = logging.getLogger(__name__)
router = Router(name="inline")

POST_PREVIEW = 600


def _article(result_id: str, title: str, description: str, text: str, markup) -> InlineQueryResultArticle:
    return InlineQueryResultArticle(
        id=result_id[:64],
        title=title[:120],
        description=description[:200],
        input_message_content=InputTextMessageContent(message_text=text, parse_mode="HTML",
                                                      link_preview_options=LinkPreviewOptions(is_disabled=True)),
        reply_markup=markup,
    )


@router.inline_query()
async def on_inline(query: InlineQuery, session: AsyncSession) -> None:
    settings = get_settings()
    tg = query.from_user
    user = await user_repo.get_by_telegram_id(session, tg.id)
    lang = user.language if user is not None and user.language else resolve_language(tg.language_code)
    payload = f"ref_{user.referral_code}" if user is not None else "inline"
    link = inline.bot_link(settings.bot_username, payload)
    text = (query.query or "").strip()
    results: list[InlineQueryResultArticle] = []

    if text:
        parsed = inline_poll_service.parse(text)
        if parsed is None:
            question = inline_poll_service.question_only(text)
            parsed = (question, inline_poll_service.default_options(lang)) if question else None
        if parsed is not None:
            poll = await inline_poll_service.draft(session, tg.id, lang, *parsed)
            results.append(_article(
                f"poll:{poll.token}", t(lang, "inline_poll_title"),
                parsed[0] + " — " + " / ".join(parsed[1]),
                inline_poll_service.render(poll), await poll_markup(session, poll),
            ))

    results.append(_article(
        "invite", t(lang, "inline_invite_title"), t(lang, "inline_invite_desc"),
        t(lang, "inline_invite_text"), inline.invite_card(lang, link),
    ))

    if not text:
        for post in await top_posts(session, limit=5):
            body = post.text if len(post.text) <= POST_PREVIEW else post.text[: POST_PREVIEW - 1] + "…"
            tag = t(lang, "channel_tag_" + ("confession" if post.kind == "confession" else
                                            "question" if post.kind == "question" else "community"))
            results.append(_article(
                f"post:{post.id}", f"{tag} · ❤️ {post.likes_count}", body[:120],
                t(lang, "inline_post_text", tag=tag, text=html.escape(body), likes=post.likes_count,
                  comments=post.comments_count),
                inline.invite_card(lang, link),
            ))

    try:
        await query.answer(
            results, cache_time=5 if text else 60, is_personal=True,
            button=InlineQueryResultsButton(text=t(lang, "inline_hint"), start_parameter="inline"),
        )
    except TelegramBadRequest as exc:  # query too old (the person kept typing)
        logger.debug("inline answer failed: %s", exc)


@router.callback_query(InlinePollCB.filter())
async def on_poll_vote(callback: CallbackQuery, callback_data: InlinePollCB, session: AsyncSession, bot: Bot) -> None:
    lang = resolve_language(callback.from_user.language_code)
    poll = await inline_poll_service.get(session, callback_data.token)
    if poll is None:
        await callback.answer(t(lang, "poll_gone"), show_alert=True)
        return
    status = await inline_poll_service.vote(session, poll, callback.from_user.id, callback_data.option)
    options = inline_poll_service.options_of(poll)
    if status is None:
        await callback.answer()
        return
    choice = options[callback_data.option]
    if status == inline_poll_service.VOTE_SAME:
        await callback.answer(t(lang, "poll_already", option=choice))
        return
    await callback.answer(t(lang, "poll_voted" if status == inline_poll_service.VOTE_NEW else "poll_changed", option=choice))
    text = inline_poll_service.render(poll)
    markup = await poll_markup(session, poll)
    try:
        if callback.inline_message_id:
            await bot.edit_message_text(text=text, inline_message_id=callback.inline_message_id, reply_markup=markup)
        elif callback.message is not None:
            await callback.message.edit_text(text, reply_markup=markup)
    except (TelegramBadRequest, TelegramRetryAfter) as exc:
        # "message is not modified" or too many edits at once: the next vote shows the totals.
        logger.debug("poll edit skipped: %s", exc)
