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
    if target is not None:
        try:
            await target.answer(t(lang, "error_generic"))
        except TelegramAPIError:
            pass
    return True
