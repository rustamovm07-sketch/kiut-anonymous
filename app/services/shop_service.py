"""v17 shop: everything sold for Telegram Stars.

* tiers   "t.<tier>.<plan>"  Plus ... VIP+ for a week / 1 / 3 / 12 months
* points  "pts.<n>"          points packs
* gifts   "g.<code>"         a gift sent right away (arg: receiver id, "a" suffix = anonymous)
* extras  "boost.<n>" / "spin.<n>"   spotlight boosts / lucky spins kept as credits
* stickers "stk.<pack>"      a sticker pack for good

Rules (as for Premium): nothing is given when the invoice is made; `record` runs only after
Telegram's successful_payment and gives the goods exactly once per charge id.
Invoice payload: "s:<user id>:<sku>:<arg>:<nonce>" (Telegram allows 128 bytes).
"""

from __future__ import annotations

import logging
import secrets
from dataclasses import dataclass

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import plans, stickers
from app.core.config import Settings
from app.database.models import ITEM_STICKERS, PROVIDER_STARS, SOURCE_PAYMENT, SOURCE_POINTS, Payment, User, UserItem
from app.database.repositories import chat_repo, user_repo
from app.services import billing_service, luxe_service
from app.services.errors import ServiceError

logger = logging.getLogger(__name__)

CURRENCY = "XTR"
# v20: what a Star is worth when paying with points: the rate of the biggest points pack
# (8000 for 250 Stars = 32), so points never make Stars goods cheaper than Stars themselves.
POINTS_PER_STAR = 32
SPIN_POINTS = 40  # one extra lucky spin bought with points (its prize averages ~17)
POINT_PACKS: dict[int, int] = {500: 25, 1200: 50, 3000: 110, 8000: 250}  # points -> Stars
BOOST_PACKS: dict[int, int] = {5: 30, 20: 100}  # boosts -> Stars
SPIN_PACKS: dict[int, int] = {10: 25, 50: 100}  # spins -> Stars


@dataclass(slots=True, frozen=True)
class Item:
    sku: str
    stars: int
    kind: str  # tier | points | gift | boost | spin | stickers


def tier_price(settings: Settings, tier: str, plan_code: str) -> int:
    plan = billing_service.plan_by_code(plan_code)
    base = max(1, round(settings.premium_stars_price * plans.PRICE_SHARE[tier]))
    return billing_service._discounted(base, plan)  # same week share / long-plan discounts as Premium


def item(settings: Settings, sku: str) -> Item | None:
    kind, _, rest = sku.partition(".")
    if kind == "t":
        tier, _, plan_code = rest.partition(".")
        if plans.valid(tier) and billing_service.plan_by_code(plan_code) is not None:
            return Item(sku, tier_price(settings, tier, plan_code), "tier")
    elif kind == "pts" and rest.isdigit() and int(rest) in POINT_PACKS:
        return Item(sku, POINT_PACKS[int(rest)], "points")
    elif kind == "g" and rest in luxe_service.GIFTS:
        return Item(sku, luxe_service.stars_price(rest), "gift")
    elif kind == "boost" and rest.isdigit() and int(rest) in BOOST_PACKS:
        return Item(sku, BOOST_PACKS[int(rest)], "boost")
    elif kind == "spin" and rest.isdigit() and int(rest) in SPIN_PACKS:
        return Item(sku, SPIN_PACKS[int(rest)], "spin")
    elif kind == "stk" and rest in stickers.PACKS and stickers.PACKS[rest][0] == "stars":
        return Item(sku, int(stickers.PACKS[rest][1]), "stickers")
    return None


def points_price(found: Item, sku: str) -> int | None:
    """v20: the price in points, or None when it is sold only for Stars (points packs) or
    elsewhere (gifts go through the gift sheet, always for points)."""
    if found.kind in ("tier", "stickers"):
        return found.stars * POINTS_PER_STAR
    if found.kind == "boost":
        return int(sku.split(".")[1]) * luxe_service.BOOST_COST
    if found.kind == "spin":
        return int(sku.split(".")[1]) * SPIN_POINTS
    return None


async def owned_packs(session: AsyncSession, user_id: int) -> set[str]:
    rows = await session.execute(
        select(UserItem.code).where(UserItem.user_id == user_id, UserItem.kind == ITEM_STICKERS)
    )
    return set(rows.scalars())


async def catalog(session: AsyncSession, settings: Settings, user: User) -> dict:
    owned = await owned_packs(session, user.id)
    tiers = []
    for row in plans.overview(settings):
        row["prices"] = {p.code: tier_price(settings, row["tier"], p.code) for p in billing_service.PLANS}
        row["points"] = {p.code: tier_price(settings, row["tier"], p.code) * POINTS_PER_STAR for p in billing_service.PLANS}
        row["days"] = {p.code: billing_service.plan_days(settings, p) for p in billing_service.PLANS}
        tiers.append(row)
    return {
        "tier": plans.tier_of(user),
        "premium_until": user.premium_until.isoformat() if user.has_premium() and user.premium_until else None,
        "tiers": tiers,
        "plans": [p.code for p in billing_service.PLANS],
        "points": [{"sku": f"pts.{n}", "points": n, "stars": s} for n, s in POINT_PACKS.items()],
        "boosts": [{"sku": f"boost.{n}", "count": n, "stars": s, "points": n * luxe_service.BOOST_COST}
                   for n, s in BOOST_PACKS.items()],
        "spins": [{"sku": f"spin.{n}", "count": n, "stars": s, "points": n * SPIN_POINTS} for n, s in SPIN_PACKS.items()],
        "stickers": [{**p, "points": int(p["value"]) * POINTS_PER_STAR if p["access"] == "stars" else None}
                     for p in stickers.catalog(user, owned, settings)],
        "points_per_star": POINTS_PER_STAR,
        "gifts": luxe_service.gift_catalog(user),
        "balance": {"points": user.points, "boosts": user.boost_credits or 0, "spins": user.spin_credits or 0},
    }


def make_payload(user: User, sku: str, arg: str = "") -> str:
    return f"s:{user.id}:{sku}:{arg}:{secrets.token_hex(6)}"


def parse_payload(payload: str) -> tuple[int, str, str] | None:
    """-> (user id, sku, arg)"""
    parts = payload.split(":")
    if len(parts) != 5 or parts[0] != "s" or not parts[1].isdigit():
        return None
    return int(parts[1]), parts[2], parts[3]


def _gift_arg(arg: str) -> tuple[int, bool] | None:
    anonymous = arg.endswith("a")
    raw = arg[:-1] if anonymous else arg
    return (int(raw), anonymous) if raw.isdigit() else None


async def check(session: AsyncSession, settings: Settings, user: User, sku: str, arg: str = "") -> Item:
    """Can this person buy this now? -> the item (raises ServiceError)."""
    found = item(settings, sku)
    if found is None:
        raise ServiceError("invalid")
    if user.is_banned_now():
        raise ServiceError("banned", 403)
    if found.kind == "tier":
        tier = sku.split(".")[1]
        # A lower tier while a higher one runs would waste the higher one's days.
        if plans.rank_of(user) > plans.RANK[tier]:
            raise ServiceError("tier_lower", 409)
    elif found.kind == "gift":
        raise ServiceError("invalid")  # v20: gifts are bought with points only (the gift sheet)
    elif found.kind == "stickers":
        pack = sku.split(".", 1)[1]
        if pack in await owned_packs(session, user.id):
            raise ServiceError("already_owned", 409)
    return found


async def check_pre_checkout(session: AsyncSession, settings: Settings, telegram_id: int, payload: str,
                             currency: str, total: int) -> str:
    """"" = fine, else a reason the payment is refused."""
    parsed = parse_payload(payload)
    if parsed is None:
        return "payload"
    user = await user_repo.get_by_id(session, parsed[0])
    if user is None or user.telegram_id != telegram_id:
        return "user"
    try:
        found = await check(session, settings, user, parsed[1], parsed[2])
    except ServiceError as exc:
        return exc.code
    if currency != CURRENCY or total != found.stars:
        return "price"
    return ""


@dataclass(slots=True)
class Purchase:
    user: User | None
    kind: str
    sku: str
    duplicate: bool = False
    gift_to: int | None = None
    anonymous: bool = False


async def record(session: AsyncSession, settings: Settings, telegram_id: int, charge_id: str, payload: str,
                 currency: str, total: int) -> Purchase:
    """Store the payment and give the goods (once per charge id)."""
    if await session.scalar(select(Payment).where(Payment.provider_charge_id == charge_id)) is not None:
        return Purchase(None, "", "", duplicate=True)
    parsed = parse_payload(payload)
    user = await user_repo.get_by_id(session, parsed[0]) if parsed else None
    if user is not None and user.telegram_id != telegram_id:
        user = None
    if user is None:
        user = await user_repo.get_by_telegram_id(session, telegram_id)
    sku = parsed[1] if parsed else "?"
    found = item(settings, sku)
    payment = Payment(user_id=user.id if user else None, provider=PROVIDER_STARS, provider_charge_id=charge_id[:128],
                      product=sku[:32], amount=total, currency=currency, payload=payload[:128], status="paid")
    session.add(payment)
    try:
        await session.flush()
    except IntegrityError:
        await session.rollback()
        return Purchase(None, "", "", duplicate=True)
    result = Purchase(user, found.kind if found else "", sku)
    if user is None or found is None:
        await session.commit()
        logger.error("shop payment %s without a buyer or item (sku=%s)", payment.id, sku)
        return result
    if found.kind != "gift":
        await _grant(session, settings, user, found, sku, SOURCE_PAYMENT, payment.id)
    else:  # an invoice made before v20 (gifts are points-only now)
        target = _gift_arg(parsed[2]) if parsed else None
        if target is not None and await user_repo.get_by_id(session, target[0]) is not None:
            await session.commit()
            await luxe_service.give_gift(session, user.id, target[0], sku.split(".", 1)[1], target[1])
            result.gift_to, result.anonymous = target
        else:  # the receiver is gone: the buyer keeps the value as points
            await session.execute(update(User).where(User.id == user.id).values(points=User.points + total * 10))
            result.kind, result.sku = "points", f"pts.{total * 10}"
    await session.commit()
    await session.refresh(user)
    logger.info("shop payment id=%s sku=%s stars=%s user=%s", payment.id, sku, total, user.id)
    return result


async def _grant(session: AsyncSession, settings: Settings, user: User, found: Item, sku: str, source: str,
                 payment_id: int | None = None) -> None:
    """Give a bought item (Stars or points). Caller commits."""
    if found.kind == "tier":
        _, tier, plan_code = sku.split(".")
        days = billing_service.plan_days(settings, billing_service.plan_by_code(plan_code))
        await billing_service.extend_premium(session, user, days, source, payment_id, tier=tier)
    elif found.kind == "points":
        await session.execute(update(User).where(User.id == user.id).values(points=User.points + int(sku.split(".")[1])))
    elif found.kind == "boost":
        await session.execute(update(User).where(User.id == user.id)
                              .values(boost_credits=User.boost_credits + int(sku.split(".")[1])))
    elif found.kind == "spin":
        await session.execute(update(User).where(User.id == user.id)
                              .values(spin_credits=User.spin_credits + int(sku.split(".")[1])))
    elif found.kind == "stickers":
        pack = sku.split(".", 1)[1]
        if pack not in await owned_packs(session, user.id):
            session.add(UserItem(user_id=user.id, kind=ITEM_STICKERS, code=pack, payment_id=payment_id))


async def buy_with_points(session: AsyncSession, settings: Settings, user: User, sku: str) -> Purchase:
    """v20: tiers, sticker packs, boosts and spins for points (never points packs or gifts)."""
    found = await check(session, settings, user, sku)
    price = points_price(found, sku)
    if price is None:
        raise ServiceError("invalid")
    paid = await session.execute(
        update(User).where(User.id == user.id, User.points >= price).values(points=User.points - price))
    if not paid.rowcount:
        await session.rollback()
        raise ServiceError("not_enough_points", 409)
    await session.refresh(user)
    await _grant(session, settings, user, found, sku, SOURCE_POINTS)
    await session.commit()
    await session.refresh(user)
    logger.info("points purchase sku=%s points=%s user=%s", sku, price, user.id)
    return Purchase(user, found.kind, sku)
