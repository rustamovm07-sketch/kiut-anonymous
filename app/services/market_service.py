"""v21 student market: books, supplies, lost & found, student services.

- No payments in the app: the price is information only.
- Contact never shows a Telegram account: the buyer opens the seller's chat profile and sends the
  usual chat invite, which the seller must accept (mutual consent).
- Links, @handles and phone numbers are blocked in listing texts (same rule as posts), so private
  contact data is not published by accident.
- Listings expire after LISTING_DAYS; three reports from different people hide a listing until a
  moderator looks at it.
"""

from __future__ import annotations

import logging
import re
from datetime import timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.text import clean_text, contains_link
from app.database.base import utcnow
from app.database.models import (
    LISTING_ACTIVE,
    LISTING_CATEGORIES,
    LISTING_CLOSED,
    LISTING_HIDDEN,
    MarketListing,
    User,
)
from app.database.repositories import report_repo
from app.services import campus_reports, profile_service
from app.services.errors import ServiceError

logger = logging.getLogger(__name__)

TITLE_MIN, TITLE_MAX = 3, 100
DESC_MAX = 1500
LISTING_DAYS = 30
ACTIVE_LIMIT = 10  # active listings per person
DAILY_LIMIT = 5
PRICE_MAX = 100_000_000
PAGE = 20
_PHONE_RE = re.compile(r"(?:\+?998|\b0)?[\s\-()]*\d{2}[\s\-()]*\d{3}[\s\-]*\d{2}[\s\-]*\d{2}\b")


def _check_text(*parts: str) -> None:
    joined = " ".join(parts)
    if contains_link(joined):
        raise ServiceError("links_not_allowed", 400)
    if _PHONE_RE.search(joined):
        raise ServiceError("market_no_phone", 400)


def _fields(data: dict) -> dict:
    title = clean_text(data.get("title") or "", TITLE_MAX)[:TITLE_MAX].strip()
    if len(title) < TITLE_MIN:
        raise ServiceError("market_title_short", 400)
    desc = clean_text(data.get("description") or "", DESC_MAX)[:DESC_MAX].strip()
    _check_text(title, desc)
    price = data.get("price")
    if not isinstance(price, int) or isinstance(price, bool) or price < 0:
        price = None
    else:
        price = min(price, PRICE_MAX)
    category = data.get("category")
    return {"title": title, "description": desc, "price": price,
            "category": category if category in LISTING_CATEGORIES else "other"}


async def create(session: AsyncSession, user: User, data: dict) -> MarketListing:
    now = utcnow()
    active = await session.scalar(select(func.count(MarketListing.id)).where(
        MarketListing.user_id == user.id, MarketListing.status == LISTING_ACTIVE, MarketListing.expires_at > now))
    if int(active or 0) >= ACTIVE_LIMIT:
        raise ServiceError("market_limit", 429)
    today = await session.scalar(select(func.count(MarketListing.id)).where(
        MarketListing.user_id == user.id, MarketListing.created_at >= now - timedelta(days=1)))
    if int(today or 0) >= DAILY_LIMIT:
        raise ServiceError("market_limit", 429)
    listing = MarketListing(user_id=user.id, **_fields(data), status=LISTING_ACTIVE,
                            expires_at=now + timedelta(days=LISTING_DAYS))
    session.add(listing)
    await session.commit()
    return listing


async def _own(session: AsyncSession, user: User, listing_id: int) -> MarketListing:
    listing = await session.get(MarketListing, listing_id)
    if listing is None or listing.user_id != user.id:
        raise ServiceError("not_found", 404)
    return listing


async def edit(session: AsyncSession, user: User, listing_id: int, data: dict) -> MarketListing:
    listing = await _own(session, user, listing_id)
    if listing.status == LISTING_HIDDEN:
        raise ServiceError("market_hidden", 409)
    for key, value in _fields(data).items():
        setattr(listing, key, value)
    await session.commit()
    return listing


async def close(session: AsyncSession, user: User, listing_id: int) -> MarketListing:
    listing = await _own(session, user, listing_id)
    if listing.status == LISTING_ACTIVE:
        listing.status = LISTING_CLOSED
        await session.commit()
    return listing


async def renew(session: AsyncSession, user: User, listing_id: int) -> MarketListing:
    """Put a closed / expired listing back for another LISTING_DAYS."""
    listing = await _own(session, user, listing_id)
    if listing.status == LISTING_HIDDEN:
        raise ServiceError("market_hidden", 409)
    listing.status = LISTING_ACTIVE
    listing.expires_at = utcnow() + timedelta(days=LISTING_DAYS)
    await session.commit()
    return listing


async def delete(session: AsyncSession, user: User, listing_id: int) -> None:
    listing = await _own(session, user, listing_id)
    await session.delete(listing)
    await session.commit()


async def _cards(session: AsyncSession, rows: list[MarketListing], viewer: User) -> list[dict]:
    profiles = await profile_service.profiles_for(session, list({r.user_id for r in rows}))
    now = utcnow()
    out = []
    for r in rows:
        p = profiles.get(r.user_id)
        out.append({
            "id": r.id, "category": r.category, "title": r.title, "description": r.description, "price": r.price,
            "status": "expired" if r.status == LISTING_ACTIVE and r.expires_at <= now else r.status,
            "created": r.created_at.isoformat(), "expires": r.expires_at.isoformat(),
            "mine": r.user_id == viewer.id,
            # The chat profile only (nickname / avatar), the same card people see in "People".
            "seller": {"id": r.user_id, "nickname": (p.nickname if p is not None else None) or None,
                       "avatar": (p.avatar if p is not None else None)},
        })
    return out


async def browse(session: AsyncSession, viewer: User, category: str = "", q: str = "", offset: int = 0,
                 limit: int = PAGE) -> dict:
    offset, limit = max(0, offset), max(1, min(limit, 50))
    conds = [MarketListing.status == LISTING_ACTIVE, MarketListing.expires_at > utcnow()]
    if category in LISTING_CATEGORIES:
        conds.append(MarketListing.category == category)
    query = clean_text(q or "", 60).strip()
    if len(query) >= 2:
        like = f"%{query.replace('%', '').replace('_', '')}%"
        conds.append(or_(MarketListing.title.ilike(like), MarketListing.description.ilike(like)))
    rows = list((await session.execute(select(MarketListing).where(*conds).order_by(MarketListing.id.desc())
                                       .offset(offset).limit(limit + 1))).scalars())
    more = len(rows) > limit
    return {"items": await _cards(session, rows[:limit], viewer), "next": offset + limit if more else None}


async def mine(session: AsyncSession, user: User) -> list[dict]:
    rows = list((await session.execute(select(MarketListing).where(MarketListing.user_id == user.id)
                                       .order_by(MarketListing.id.desc()).limit(50))).scalars())
    return await _cards(session, rows, user)


async def report(session: AsyncSession, user: User, listing_id: int, reason: str) -> bool:
    listing = await session.get(MarketListing, listing_id)
    if listing is None or listing.status == LISTING_HIDDEN:
        raise ServiceError("not_found", 404)
    if listing.user_id == user.id:
        raise ServiceError("invalid", 400)
    hidden = await campus_reports.add(session, user, "listing", listing)
    return hidden


async def moderation_queue(session: AsyncSession, limit: int = 50) -> list[MarketListing]:
    rows = await session.execute(select(MarketListing).where(
        or_(MarketListing.status == LISTING_HIDDEN, MarketListing.reports > 0)).order_by(MarketListing.reports.desc(),
                                                                                       MarketListing.id.desc()).limit(limit))
    return list(rows.scalars())


async def moderate(session: AsyncSession, staff: User, listing_id: int, action: str) -> MarketListing:
    listing = await session.get(MarketListing, listing_id)
    if listing is None:
        raise ServiceError("not_found", 404)
    if action == "hide":
        listing.status = LISTING_HIDDEN
    elif action == "restore":
        listing.status, listing.reports = LISTING_ACTIVE, 0
        await campus_reports.clear(session, "listing", listing.id)
    else:
        raise ServiceError("invalid", 400)
    report_repo.add_admin_log(session, staff.telegram_id, "market_" + action, listing.user_id, f"listing={listing.id}")
    await session.commit()
    return listing


async def staff_cards(session: AsyncSession, staff: User, rows: list[MarketListing]) -> list[dict]:
    cards = await _cards(session, rows, staff)
    for c, r in zip(cards, rows):
        c["reports"] = r.reports
        c["status"] = r.status
    return cards
