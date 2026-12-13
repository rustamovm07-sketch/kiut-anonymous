"""Premium subscriptions and Telegram Payments (Stars and card providers).

Rules:
* Premium is activated only after Telegram reports `successful_payment`
  (record_payment); creating an invoice never grants anything.
* Every confirmed payment is stored in `payments` (unique charge id), so a
  repeated update can never extend Premium twice.
"""

from __future__ import annotations

import logging
import secrets
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.database.base import utcnow
from app.database.models import (
    PROVIDER_STARS,
    SOURCE_ADMIN,
    SOURCE_PAYMENT,
    Payment,
    Subscription,
    User,
)
from app.database.repositories import user_repo

logger = logging.getLogger(__name__)

PLAN_PREMIUM = "premium"
METHOD_STARS = "stars"
METHOD_CARD = "card"
CURRENCY_STARS = "XTR"
CURRENCY_UZS = "UZS"


@dataclass(slots=True, frozen=True)
class Price:
    method: str
    currency: str
    amount: int  # smallest units: Stars, or tiyin for UZS
    display: str


@dataclass(slots=True, frozen=True)
class Plan:
    code: str
    months: int  # 0 = the one-week plan
    discount: int  # percent off the monthly price x months
    days: int = 0  # fixed length (week plan); 0 = PREMIUM_DAYS x months
    share: float = 0.0  # week plan: part of the monthly price


# Longer plans are cheaper per month. "1m" is the base price from .env.
# v6: a cheap one-week plan (30% of the monthly price) to try Premium.
PLANS: tuple[Plan, ...] = (
    Plan("1w", 0, 0, days=7, share=0.3),
    Plan("1m", 1, 0),
    Plan("3m", 3, 15),
    Plan("12m", 12, 40),
)
DEFAULT_PLAN = "1m"


def plan_by_code(code: str) -> Plan | None:
    return next((p for p in PLANS if p.code == code), None)


def plan_days(settings: Settings, plan: Plan) -> int:
    return plan.days or settings.premium_days * plan.months


def _discounted(base: int, plan: Plan) -> int:
    if plan.share:
        return max(1, round(base * plan.share))
    return max(1, round(base * plan.months * (100 - plan.discount) / 100))


def prices(settings: Settings, plan: Plan | None = None) -> list[Price]:
    plan = plan or plan_by_code(DEFAULT_PLAN)
    stars = _discounted(settings.premium_stars_price, plan)
    result = [Price(METHOD_STARS, CURRENCY_STARS, stars, f"{stars} Stars")]
    if settings.card_payments_enabled:
        # Round card prices to 100 UZS so they look like real prices.
        uzs = max(1000, round(_discounted(settings.premium_price_uzs, plan) / 100) * 100)
        result.append(Price(METHOD_CARD, CURRENCY_UZS, uzs * 100, f"{uzs:,} UZS".replace(",", " ")))
    return result


def price_for(settings: Settings, method: str, plan_code: str = DEFAULT_PLAN) -> Price | None:
    plan = plan_by_code(plan_code)
    if plan is None:
        return None
    return next((p for p in prices(settings, plan) if p.method == method), None)


def plans_overview(settings: Settings) -> list[dict]:
    return [
        {
            "plan": plan.code,
            "months": plan.months,
            "days": plan_days(settings, plan),
            "discount": plan.discount,
            "prices": [{"method": p.method, "currency": p.currency, "display": p.display} for p in prices(settings, plan)],
        }
        for plan in PLANS
    ]


def make_payload(user: User, method: str, plan_code: str = DEFAULT_PLAN) -> str:
    # Telegram limits payload to 128 bytes. The nonce makes each invoice unique.
    return f"p:{user.id}:{method}:{plan_code}:{secrets.token_hex(6)}"


def parse_payload(payload: str) -> tuple[int, str, str] | None:
    """-> (user_id, method, plan). Old 4-part payloads (before plans) mean the 1-month plan."""
    parts = payload.split(":")
    if parts[0:1] != ["p"] or len(parts) not in (4, 5) or not parts[1].isdigit():
        return None
    plan_code = parts[3] if len(parts) == 5 else DEFAULT_PLAN
    if plan_by_code(plan_code) is None:
        return None
    return int(parts[1]), parts[2], plan_code

async def extend_premium(
    session: AsyncSession,
    user: User,
    days: int,
    source: str,
    payment_id: int | None = None,
    tier: str = "premium",
) -> Subscription:
    """Add `days` of a paid tier on top of any remaining time. Caller commits.

    v17 tiers: a higher tier lifts the remaining days to it; a lower one (a welcome gift, points,
    an invite reward) only adds days and keeps the higher tier that runs."""
    from app.core import plans

    now = utcnow()
    active = user.has_premium(now)
    start = user.premium_until if active and user.premium_until else now
    end = start + timedelta(days=days)
    current = plans.tier_of(user) if active else plans.FREE
    if not plans.valid(tier):
        tier = plans.DEFAULT_TIER
    if plans.RANK[tier] >= plans.RANK[current]:
        user.tier = tier
    user.is_premium = True
    user.premium_until = end
    sub = Subscription(
        user_id=user.id, plan=user.tier or PLAN_PREMIUM, source=source, starts_at=start, ends_at=end,
        payment_id=payment_id,
    )
    session.add(sub)
    return sub


def welcome_key(settings: Settings, telegram_id: int) -> str:
    """Keyed hash of the Telegram id: remembers "already got the welcome gift" without the id."""
    import hashlib
    import hmac

    secret = settings.bot_token.get_secret_value().encode()
    return hmac.new(secret, f"welcome:{telegram_id}".encode(), hashlib.sha256).hexdigest()


async def grant_welcome(session: AsyncSession, settings: Settings, user: User) -> int:
    """Give new users WELCOME_PREMIUM_DAYS of Premium once per Telegram account. -> days given (0 = none)."""
    from app.database.models import SOURCE_WELCOME, WelcomeGrant

    days = settings.welcome_premium_days
    if days <= 0:
        return 0
    session.add(WelcomeGrant(key=welcome_key(settings, user.telegram_id)))
    try:
        await session.flush()
    except IntegrityError:  # this Telegram account already had it (e.g. deleted and came back)
        await session.rollback()
        await session.refresh(user)
        return 0
    await extend_premium(session, user, days, SOURCE_WELCOME)
    await session.commit()
    logger.info("welcome premium %sd for user id=%s", days, user.id)
    return days


async def premium_notices(session: AsyncSession, soon: timedelta = timedelta(hours=48)) -> list[tuple[User, str]]:
    """Users to tell "Premium ends soon" / "Premium ended" (each at most once per period).

    -> [(user, "ending" | "ended")]; premium_notice_at is updated here."""
    now = utcnow()
    rows = await session.execute(
        select(User).where(
            User.is_premium.is_(True),
            User.premium_until.is_not(None),
            User.premium_until > now - timedelta(days=2),
            User.premium_until < now + soon,
            User.bot_blocked.is_(False),
        ).limit(500)
    )
    out: list[tuple[User, str]] = []
    for user in rows.scalars():
        ended = user.premium_until <= now
        last = user.premium_notice_at
        if not ended and (last is None or last < user.premium_until - soon):
            out.append((user, "ending"))
            user.premium_notice_at = now
        elif ended and (last is None or last < user.premium_until):
            out.append((user, "ended"))
            user.premium_notice_at = now
    await session.commit()
    return out


async def revoke_premium(session: AsyncSession, user: User) -> None:
    user.is_premium = False
    user.premium_until = None
    user.tier = None


async def admin_grant(session: AsyncSession, user: User, days: int, tier: str = "premium") -> None:
    """Staff gift. v17: any tier; the chosen tier replaces the running one (staff decide)."""
    from app.core import plans

    if plans.valid(tier) and user.has_premium() and plans.rank_of(user) > plans.RANK[tier]:
        user.tier = tier  # staff may also move someone down
    await extend_premium(session, user, days, SOURCE_ADMIN, tier=tier)


@dataclass(slots=True)
class CheckoutCheck:
    ok: bool
    error: str = ""


async def check_pre_checkout(
    session: AsyncSession,
    settings: Settings,
    telegram_id: int,
    payload: str,
    currency: str,
    total_amount: int,
) -> CheckoutCheck:
    """Validate right before Telegram charges the user."""
    parsed = parse_payload(payload)
    if parsed is None:
        return CheckoutCheck(False, "payload")
    user_id, method, plan_code = parsed
    user = await user_repo.get_by_id(session, user_id)
    if user is None or user.telegram_id != telegram_id:
        return CheckoutCheck(False, "user")
    if user.is_banned_now():
        return CheckoutCheck(False, "banned")
    price = price_for(settings, method, plan_code)
    if price is None or price.currency != currency or price.amount != total_amount:
        return CheckoutCheck(False, "price")
    return CheckoutCheck(True)


@dataclass(slots=True)
class PaymentResult:
    user: User | None
    payment: Payment | None
    duplicate: bool = False


async def record_payment(
    session: AsyncSession,
    settings: Settings,
    telegram_id: int,
    charge_id: str,
    payload: str,
    currency: str,
    total_amount: int,
) -> PaymentResult:
    """Store a confirmed payment and extend Premium exactly once per charge id."""
    existing = await session.scalar(select(Payment).where(Payment.provider_charge_id == charge_id))
    if existing is not None:
        return PaymentResult(await user_repo.get_by_id(session, existing.user_id or 0), existing, duplicate=True)

    parsed = parse_payload(payload)
    user = await user_repo.get_by_id(session, parsed[0]) if parsed else None
    if user is not None and user.telegram_id != telegram_id:
        user = None
    if user is None:  # paid by an unknown sender: keep the money record for manual review
        user = await user_repo.get_by_telegram_id(session, telegram_id)

    provider = PROVIDER_STARS if currency == CURRENCY_STARS else settings.payment_provider_name
    plan = plan_by_code(parsed[2]) if parsed else None
    days = plan_days(settings, plan or plan_by_code(DEFAULT_PLAN))
    payment = Payment(
        user_id=user.id if user else None,
        provider=provider,
        provider_charge_id=charge_id[:128],
        product=f"{PLAN_PREMIUM}_{days}d",
        amount=total_amount,
        currency=currency,
        payload=payload[:128],
        status="paid",
    )
    session.add(payment)
    try:
        await session.flush()
    except IntegrityError:  # the same update processed concurrently
        await session.rollback()
        existing = await session.scalar(select(Payment).where(Payment.provider_charge_id == charge_id))
        return PaymentResult(await user_repo.get_by_id(session, existing.user_id or 0) if existing else None, existing, True)

    if user is not None:
        await extend_premium(session, user, days, SOURCE_PAYMENT, payment.id)
    await session.commit()
    logger.info("payment id=%s provider=%s amount=%s %s user=%s", payment.id, provider, total_amount, currency, payment.user_id)
    return PaymentResult(user, payment)


async def revenue(session: AsyncSession, since=None) -> dict[str, int]:
    stmt = select(Payment.currency, func.coalesce(func.sum(Payment.amount), 0)).where(Payment.status == "paid")
    if since is not None:
        stmt = stmt.where(Payment.created_at >= since)
    rows = await session.execute(stmt.group_by(Payment.currency))
    return {currency: int(total) for currency, total in rows}
