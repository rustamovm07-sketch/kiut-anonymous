"""Global error handler: log everything, show users a neutral message."""

from __future__ import annotations

import logging

from aiogram import Router
from aiogram.exceptions import TelegramAPIError
from aiogram.types import ErrorEvent

from app.localization import resolve_language, t

logger = logging.getLogger(__name__)
router = Router(name="errors")


@router.errors()
async def on_error(event: ErrorEvent) -> bool:
    update = event.update
    logger.exception(
        "unhandled error in update id=%s: %s", update.update_id, event.exception,
        exc_info=event.exception,
    )
    target = update.message or (update.callback_query.message if update.callback_query else None)
    source = update.message or update.callback_query
    lang = resolve_language(
        source.from_user.language_code if source is not None and source.from_user else None
    )
    # v22 (audit): a button under an old / deleted message has no answerable message
    # (InaccessibleMessage): answer the button instead of failing inside the error handler.
    if update.callback_query is not None:
        try:
            await update.callback_query.answer(t(lang, "error_generic"), show_alert=False)
        except Exception:
            pass
        return True
    if target is not None and getattr(target, "chat", None) is not None and target.chat.type == "private":
        try:
            await target.answer(t(lang, "error_generic"))
        except (TelegramAPIError, AttributeError):
            pass
    return True
