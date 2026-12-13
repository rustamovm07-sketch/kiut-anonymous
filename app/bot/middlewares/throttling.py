"""Anti-flood: limits messages and button presses per user."""

from __future__ import annotations

import logging
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, InlineQuery, Message, TelegramObject

from app.core.security import RateLimiter
from app.localization import resolve_language, t

logger = logging.getLogger(__name__)


class ThrottlingMiddleware(BaseMiddleware):
    def __init__(
        self, limiter: RateLimiter, message_limit: int, callback_limit: int, window: int
    ) -> None:
        self.limiter = limiter
        self.message_limit = message_limit
        self.callback_limit = callback_limit
        self.window = window

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user = getattr(event, "from_user", None)
        if user is None:
            return await handler(event, data)
        if isinstance(event, Message) and event.successful_payment is not None:
            return await handler(event, data)  # never drop a confirmed payment

        if isinstance(event, CallbackQuery):
            allowed = await self.limiter.hit(f"cb:{user.id}", self.callback_limit, self.window)
            if not allowed:
                await event.answer(t(resolve_language(user.language_code), "throttled"))
                return None
            return await handler(event, data)

        if isinstance(event, InlineQuery):
            # v22 (audit): every keystroke of "@bot ..." is a query and may create a poll draft;
            # too many are dropped without an answer (Telegram simply shows nothing new).
            if await self.limiter.hit(f"iq:{user.id}", self.message_limit * 3, self.window):
                return await handler(event, data)
            return None

        allowed = await self.limiter.hit(f"msg:{user.id}", self.message_limit, self.window)
        if allowed:
            return await handler(event, data)

        # Warn only once per window, then drop silently. v22 (audit): never in a group - the
        # warning would be posted into the group chat for everyone to see.
        private = isinstance(event, Message) and event.chat.type == "private"
        if private and await self.limiter.hit(f"warn:{user.id}", 1, self.window):
            await event.answer(t(resolve_language(user.language_code), "throttled"))
        return None
