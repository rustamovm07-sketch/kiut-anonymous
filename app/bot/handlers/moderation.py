"""Approve / reject buttons on new posts and polls sent to moderators."""

from __future__ import annotations

import html

from aiogram import Router
from aiogram.types import CallbackQuery
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.keyboards.callbacks import ModerationCB
from app.core.config import get_settings
from app.database.models import User
from app.localization import t
from app.services import admin_service
from app.services.errors import ServiceError

router = Router(name="moderation")


@router.callback_query(ModerationCB.filter())
async def on_moderate(
    callback: CallbackQuery,
    callback_data: ModerationCB,
    session: AsyncSession,
    lang: str,
    user: User | None,
    notifier=None,
) -> None:
    settings = get_settings()
    if user is None or not admin_service.can(user, settings, "moderate"):
        await callback.answer(t(lang, "admin_forbidden"), show_alert=True)
        return
    try:
        obj = await admin_service.moderate(
            session, settings, user, callback_data.target, callback_data.item_id, callback_data.approve
        )
    except ServiceError:
        await callback.answer(t(lang, "admin_already_moderated"), show_alert=True)
        try:
            await callback.message.edit_reply_markup(reply_markup=None)
        except Exception:  # v22 (audit): an old message can no longer be edited
            pass
        return
    await callback.answer()
    if notifier is not None and obj.author_id is not None:
        kind = callback_data.target
        notifier.user(obj.author_id, f"notify_{kind}_{'approved' if callback_data.approve else 'rejected'}")
    verdict = t(lang, "admin_approved" if callback_data.approve else "admin_rejected")
    who = html.escape(callback.from_user.full_name)
    try:
        await callback.message.edit_text(f"{callback.message.html_text}\n\n<b>{verdict}</b> — {who}")
    except Exception:  # the decision is saved; only the label could not be added
        try:
            await callback.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass
