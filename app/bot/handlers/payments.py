"""Telegram Payments: Stars (XTR) and card providers (Payme / Click via @BotFather).

Premium is granted only in `successful_payment`, after Telegram has charged
the user; pre_checkout only validates the invoice.
"""

from __future__ import annotations

import logging

from aiogram import F, Router
from aiogram.types import Message, PreCheckoutQuery
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.utils import format_dt
from app.core.config import get_settings
from app.database.repositories import user_repo
from app.localization import resolve_language, t
from app.core import plans
from app.services import billing_service, profile_service, shop_service
from app.webapp.hub import ChatHub

logger = logging.getLogger(__name__)
router = Router(name="payments")


@router.pre_checkout_query()
async def pre_checkout(query: PreCheckoutQuery, session: AsyncSession) -> None:
    if query.invoice_payload.startswith("s:"):  # v17 shop
        error = await shop_service.check_pre_checkout(
            session, get_settings(), query.from_user.id, query.invoice_payload, query.currency, query.total_amount
        )
        check = billing_service.CheckoutCheck(not error, error)
    else:
        check = await billing_service.check_pre_checkout(
            session, get_settings(), query.from_user.id, query.invoice_payload, query.currency, query.total_amount
        )
    if check.ok:
        await query.answer(ok=True)
        return
    user = await user_repo.get_by_telegram_id(session, query.from_user.id)
    lang = (user.language if user and user.language else None) or resolve_language(query.from_user.language_code)
    logger.warning("pre_checkout rejected for tg=%s: %s", query.from_user.id, check.error)
    await query.answer(ok=False, error_message=t(lang, "payment_rejected"))


async def _shop_payment(message: Message, session: AsyncSession, lang: str, hub: ChatHub | None) -> None:
    payment = message.successful_payment
    result = await shop_service.record(
        session,
        get_settings(),
        message.from_user.id,
        payment.telegram_payment_charge_id,
        payment.invoice_payload,
        payment.currency,
        payment.total_amount,
    )
    if result.duplicate:
        return
    user = result.user
    if user is None or not result.kind:
        logger.error("shop payment %s could not be matched (tg=%s)", payment.telegram_payment_charge_id,
                     message.from_user.id)
        await message.answer(t(lang, "payment_unknown_user"))
        return
    lang = user.language or lang
    rest = result.sku.split(".", 1)[1] if "." in result.sku else ""
    if result.kind == "tier":
        tier = plans.tier_of(user)
        text = t(lang, "shop_paid_tier", tier=t(lang, f"app_tier_{tier}"), until=format_dt(user.premium_until))
    elif result.kind == "points":
        text = t(lang, "shop_paid_points", n=rest, points=user.points)
    elif result.kind == "boost":
        text = t(lang, "shop_paid_boost", n=rest, total=user.boost_credits or 0)
    elif result.kind == "spin":
        text = t(lang, "shop_paid_spin", n=rest, total=user.spin_credits or 0)
    elif result.kind == "stickers":
        text = t(lang, "shop_paid_stickers", pack=t(lang, f"app_stk_pack_{rest}"))
    elif result.kind == "gift" and result.gift_to:
        text = t(lang, "shop_paid_gift", gift=t(lang, f"app_gift_{rest}"))
    else:
        text = t(lang, "shop_paid_points", n=rest or "-", points=user.points)
    await message.answer(text)
    if hub is None:
        return
    await hub.refresh_prefs(user.id)
    await hub.send(user.id, {"type": "shop", "kind": result.kind, "sku": result.sku, "points": user.points})
    if result.kind == "gift" and result.gift_to:
        sender = None
        if not result.anonymous:
            prof = await profile_service.get_profile(session, user.id)
            sender = {"id": user.id, "nickname": prof.nickname if prof is not None else None}
        await hub.send(result.gift_to, {"type": "gift", "gift": rest, "from": sender, "anonymous": result.anonymous})
        if not hub.is_online(result.gift_to) and hub.notifier is not None:
            hub.notifier.user(result.gift_to, "notify_gift_stars")


@router.message(F.successful_payment)
async def successful_payment(message: Message, session: AsyncSession, lang: str, hub: ChatHub | None = None) -> None:
    payment = message.successful_payment
    if payment.invoice_payload.startswith("s:"):
        await _shop_payment(message, session, lang, hub)
        return
    result = await billing_service.record_payment(
        session,
        get_settings(),
        message.from_user.id,
        payment.telegram_payment_charge_id,
        payment.invoice_payload,
        payment.currency,
        payment.total_amount,
    )
    if result.duplicate:
        return
    if result.user is None:
        logger.error("payment %s from unknown user tg=%s", payment.telegram_payment_charge_id, message.from_user.id)
        await message.answer(t(lang, "payment_unknown_user"))
        return
    await message.answer(t(lang, "payment_success", until=format_dt(result.user.premium_until)))
