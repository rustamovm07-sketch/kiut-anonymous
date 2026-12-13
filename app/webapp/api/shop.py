"""v17 shop API: the catalog and Telegram Stars invoices (goods are given in successful_payment)."""

from __future__ import annotations

import logging

from aiogram.types import LabeledPrice
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import plans, stickers
from app.database.models import User
from app.localization import t
from app.services import luxe_service, shop_service
from app.webapp.api.deps import Deps

logger = logging.getLogger(__name__)


class ShopInvoiceIn(BaseModel):
    sku: str
    to: int | None = None  # gifts: the receiver
    anonymous: bool = False


def _title(lang: str, sku: str, kind: str) -> tuple[str, str]:
    """Invoice title and description in the buyer's language."""
    head, _, rest = sku.partition(".")
    if kind == "tier":
        tier, _, plan = rest.partition(".")
        name = t(lang, f"app_tier_{tier}")
        return (t(lang, "shop_invoice_tier", tier=name, plan=t(lang, f"app_plan_{plan}")),
                t(lang, "shop_invoice_tier_desc", tier=name))
    if kind == "points":
        return t(lang, "shop_invoice_points", n=rest), t(lang, "shop_invoice_points_desc", n=rest)
    if kind == "gift":
        return t(lang, "shop_invoice_gift", gift=t(lang, f"app_gift_{rest}")), t(lang, "shop_invoice_gift_desc")
    if kind == "boost":
        return t(lang, "shop_invoice_boost", n=rest), t(lang, "shop_invoice_boost_desc")
    if kind == "spin":
        return t(lang, "shop_invoice_spin", n=rest), t(lang, "shop_invoice_spin_desc")
    return t(lang, "shop_invoice_stickers", pack=t(lang, f"app_stk_pack_{rest}")), t(lang, "shop_invoice_stickers_desc")


def build(deps: Deps) -> APIRouter:
    router = APIRouter(prefix="/api")
    settings = deps.settings

    @router.get("/shop")
    async def shop(user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        return await shop_service.catalog(session, settings, user)

    @router.get("/stickers")
    async def sticker_packs(user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        owned = await shop_service.owned_packs(session, user.id)
        return {"packs": stickers.catalog(user, owned, settings)}

    @router.post("/shop/points")
    async def buy_points(body: ShopInvoiceIn, user: User = Depends(deps.member),
                         session: AsyncSession = Depends(deps.session)):
        """v20: buy a tier / sticker pack / boosts / spins with points."""
        got = await shop_service.buy_with_points(session, settings, user, body.sku[:40])
        if deps.hub is not None:
            await deps.hub.refresh_prefs(user.id)
        return {"ok": True, "kind": got.kind, "points": user.points, "tier": plans.tier_of(user),
                "premium_until": user.premium_until.isoformat() if user.premium_until else None}

    @router.post("/shop/invoice")
    async def invoice(body: ShopInvoiceIn, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        sku = body.sku[:40]
        arg = ""
        if sku.startswith("g."):
            if body.to is None:
                raise HTTPException(status_code=422, detail="invalid")
            arg = f"{body.to}{'a' if body.anonymous else ''}"
        found = await shop_service.check(session, settings, user, sku, arg)
        bot = getattr(deps.notifier, "bot", None)
        if bot is None:
            raise HTTPException(status_code=503, detail="payments_unavailable")
        title, description = _title(user.language or "uz", sku, found.kind)
        try:
            link = await bot.create_invoice_link(
                title=title[:32], description=description[:255], payload=shop_service.make_payload(user, sku, arg),
                provider_token="", currency=shop_service.CURRENCY,
                prices=[LabeledPrice(label=title[:32], amount=found.stars)],
            )
        except Exception as exc:
            logger.warning("shop invoice link failed (%s): %s", sku, exc)
            raise HTTPException(status_code=502, detail="payments_unavailable")
        return {"link": link, "stars": found.stars}

    _ = luxe_service
    return router
