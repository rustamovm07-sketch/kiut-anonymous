"""Rewards, referral, notification settings and Premium purchase."""

from __future__ import annotations

import logging

from aiogram.types import LabeledPrice
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import User
from app.localization import t
from app.services import billing_service, rewards_service, user_service
from app.webapp.api.deps import Deps, iso

logger = logging.getLogger(__name__)


class SettingsIn(BaseModel):
    notify_comments: bool | None = None
    notify_matches: bool | None = None
    notify_system: bool | None = None
    hide_read: bool | None = None
    hide_typing: bool | None = None
    same_language: bool | None = None
    show_premium_badge: bool | None = None


class DesignIn(BaseModel):
    design: str


class InvoiceIn(BaseModel):
    method: str
    plan: str = billing_service.DEFAULT_PLAN


def build(deps: Deps) -> APIRouter:
    router = APIRouter(prefix="/api")
    settings = deps.settings

    def referral_link(user: User) -> str:
        return f"https://t.me/{settings.bot_username}?start=ref_{user.referral_code}"

    @router.get("/me/rewards")
    async def rewards(user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        return {
            **rewards_service.reward_status(user),
            "referral": {
                **await rewards_service.referral_stats(session, user, settings),
                "link": referral_link(user),
                "bonus": settings.referral_bonus_points,
                # v8: the app can open Telegram's chat picker with the invite card (inline mode).
                "inline": True,
            },
            "redeem": dict(zip(("cost", "days"), rewards_service.redeem_offer(settings))),
            "premium": user.has_premium(),
            "premium_until": iso(user.premium_until),
        }

    @router.post("/me/daily")
    async def daily(user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        result = await rewards_service.claim_daily(session, user)
        return {"claimed": result.claimed, "awarded": result.points, **rewards_service.reward_status(user)}

    @router.post("/me/redeem")
    async def redeem(user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        if not await rewards_service.redeem_premium(session, settings, user):
            raise HTTPException(status_code=409, detail="not_enough_points")
        return {"points": user.points, "premium": user.has_premium(), "premium_until": iso(user.premium_until)}

    @router.get("/me/settings")
    async def get_settings(user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        return await user_service.get_notify_settings(session, user)

    @router.post("/me/settings")
    async def set_settings(
        body: SettingsIn, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)
    ):
        result = await user_service.update_notify_settings(session, user, body.model_dump(exclude_none=True))
        if deps.hub is not None:
            await deps.hub.refresh_prefs(user.id)
        return result

    @router.post("/me/design")
    async def set_design(body: DesignIn, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        """v10: the app design ("minimal" for everyone, the others with Premium)."""
        return await user_service.set_design(session, user, body.design[:16])

    @router.get("/me/blocked")
    async def blocked(user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        return {"items": await user_service.list_blocked(session, user)}

    @router.post("/me/blocked/{block_id}/remove")
    async def unblock(block_id: int, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        await user_service.unblock(session, user, block_id)
        return {"ok": True}

    @router.get("/premium")
    async def premium(user: User = Depends(deps.member)):
        return {
            "premium": user.has_premium(),
            "premium_until": iso(user.premium_until),
            "days": settings.premium_days,
            "prices": [
                {"method": p.method, "currency": p.currency, "display": p.display}
                for p in billing_service.prices(settings)
            ],
            "plans": billing_service.plans_overview(settings),
            "post_limit": settings.post_daily_limit_premium,
            "provider": settings.payment_provider_name if settings.card_payments_enabled else None,
        }

    @router.post("/premium/invoice")
    async def invoice(body: InvoiceIn, user: User = Depends(deps.member)):
        plan = billing_service.plan_by_code(body.plan)
        price = billing_service.price_for(settings, body.method, body.plan)
        if price is None or plan is None:
            raise HTTPException(status_code=422, detail="invalid")
        days = billing_service.plan_days(settings, plan)
        bot = getattr(deps.notifier, "bot", None)
        if bot is None:
            raise HTTPException(status_code=503, detail="payments_unavailable")
        lang = user.language or "uz"
        title = t(lang, "invoice_title", days=days)
        description = t(lang, "invoice_description", days=days)
        try:
            link = await bot.create_invoice_link(
                title=title[:32],
                description=description[:255],
                payload=billing_service.make_payload(user, price.method, plan.code),
                provider_token=(
                    "" if price.method == billing_service.METHOD_STARS
                    else settings.payment_provider_token.get_secret_value()
                ),
                currency=price.currency,
                prices=[LabeledPrice(label=title[:32], amount=price.amount)],
            )
        except Exception as exc:
            logger.warning("invoice link failed (%s): %s", price.method, exc)
            raise HTTPException(status_code=502, detail="payments_unavailable")
        return {"link": link}

    return router
