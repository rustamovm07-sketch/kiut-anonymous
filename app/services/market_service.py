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
from datetime import date, timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.text import TASHKENT_TZ, clean_text, contains_link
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
# v22.1 lost & found
LOST_FOUND = ("lost", "found")
PLACE_MAX = 80
LOST_DAYS_BACK = 90
PHOTO_SIDE = 1280
MATCH_DAYS = 45
MATCH_LIMIT = 5
_WORD_RE = re.compile(r"[^\W\d_]{3,}", re.UNICODE)
# filler words that say nothing about the thing itself (uz / ru / en)
_STOP = {"yoqotdim", "qotdim", "qotgan", "qoldi", "qolgan", "yoqoldi", "topdim", "topgan", "topildi", "kimning", "egasi", "iltimos", "bilan",
         "uchun", "rangli", "qora", "потерял", "потеряла", "нашел", "нашёл", "нашла", "найден", "чей",
         "пожалуйста", "lost", "found", "please", "with", "the", "and", "near", "black", "white"}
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
    category = category if category in LISTING_CATEGORIES else "other"
    place = " ".join(clean_text(data.get("place") or "", PLACE_MAX).split())[:PLACE_MAX]
    _check_text(place)
    happened = None
    if category in LOST_FOUND:
        price = None  # nothing is sold here
        happened = _day(data.get("happened_on"))
    return {"title": title, "description": desc, "price": price, "category": category,
            "place": place, "happened_on": happened}


def _day(value: object) -> str | None:
    """Optional YYYY-MM-DD, not in the future and not older than LOST_DAYS_BACK."""
    if not value:
        return None
    try:
        day = date.fromisoformat(str(value)[:10])
    except ValueError:
        raise ServiceError("lf_bad_date", 400) from None
    today = utcnow().astimezone(TASHKENT_TZ).date()
    if day > today or day < today - timedelta(days=LOST_DAYS_BACK):
        raise ServiceError("lf_bad_date", 400)
    return day.isoformat()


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


async def delete(session: AsyncSession, user: User, listing_id: int, settings: Settings | None = None) -> None:
    listing = await _own(session, user, listing_id)
    photo = listing.photo
    await session.delete(listing)
    await session.commit()
    if settings is not None and photo:
        from app.services import media_service

        media_service.delete_file(settings, "market", photo)


# ------------------------------------------------------------------ v22.1 photo (any listing)

async def set_photo(session: AsyncSession, settings: Settings, user: User, listing_id: int, raw: str | None) -> str | None:
    """Add / replace (raw = base64 image) or remove (raw = None) the listing's one photo.
    The image is re-encoded on the server (EXIF / location data removed)."""
    from app.services import media_service

    listing = await _own(session, user, listing_id)
    if listing.status == LISTING_HIDDEN:
        raise ServiceError("market_hidden", 409)
    old = listing.photo
    listing.photo = media_service.save_file(settings, "market", media_service.process_image(raw, PHOTO_SIDE)) if raw else None
    await session.commit()
    media_service.delete_file(settings, "market", old)
    return photo_url(listing)


def photo_url(listing: MarketListing) -> str | None:
    return f"/media/market/{listing.photo}" if listing.photo else None


# ------------------------------------------------------------------ v22.1 lost & found matching

def _words(*texts: str) -> set[str]:
    out = set()
    for text in texts:
        for w in _WORD_RE.findall((text or "").lower().replace("ʻ", "'").replace("‘", "'")):
            if len(w) >= 4 and w not in _STOP:
                out.add(w[:6])  # a rough stem: "telefonim" ~ "telefon", "ключи" ~ "ключей"
    return out


async def similar(session: AsyncSession, listing: MarketListing, limit: int = MATCH_LIMIT) -> list[MarketListing]:
    """Active listings of the opposite kind (lost <-> found) that share words with this one."""
    if listing.category not in LOST_FOUND:
        return []
    other = "found" if listing.category == "lost" else "lost"
    now = utcnow()
    rows = (await session.execute(select(MarketListing).where(
        MarketListing.category == other, MarketListing.status == LISTING_ACTIVE, MarketListing.expires_at > now,
        MarketListing.user_id != listing.user_id, MarketListing.created_at >= now - timedelta(days=MATCH_DAYS),
    ).order_by(MarketListing.id.desc()).limit(300))).scalars().all()
    mine = _words(listing.title, listing.description)
    if not mine:
        return []
    scored = []
    for r in rows:
        score = len(mine & _words(r.title, r.description))
        if score:
            scored.append((score, r.id, r))
    scored.sort(key=lambda x: (-x[0], -x[1]))
    return [r for _, _, r in scored[:limit]]


async def similar_cards(session: AsyncSession, viewer: User, listing_id: int) -> list[dict]:
    listing = await session.get(MarketListing, listing_id)
    if listing is None or listing.status == LISTING_HIDDEN:
        raise ServiceError("not_found", 404)
    return await _cards(session, await similar(session, listing), viewer)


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
            "place": r.place or "", "happened_on": r.happened_on, "photo": photo_url(r),  # v22.1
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
    elif category == "lf":  # v22.1: the lost & found board (both kinds)
        conds.append(MarketListing.category.in_(LOST_FOUND))
    else:  # v22.1: lost & found has its own board; the market shows things to buy / sell / swap
        conds.append(MarketListing.category.not_in(LOST_FOUND))
    query = clean_text(q or "", 60).strip()
    if len(query) >= 2:
        like = f"%{query.replace('%', '').replace('_', '')}%"
        conds.append(or_(MarketListing.title.ilike(like), MarketListing.description.ilike(like)))
    rows = list((await session.execute(select(MarketListing).where(*conds).order_by(MarketListing.id.desc())
                                       .offset(offset).limit(limit + 1))).scalars())
    more = len(rows) > limit
    return {"items": await _cards(session, rows[:limit], viewer), "next": offset + limit if more else None}


async def mine(session: AsyncSession, user: User, lost_found: bool | None = None) -> list[dict]:
    conds = [MarketListing.user_id == user.id]
    if lost_found is True:
        conds.append(MarketListing.category.in_(LOST_FOUND))
    elif lost_found is False:
        conds.append(MarketListing.category.not_in(LOST_FOUND))
    rows = list((await session.execute(select(MarketListing).where(*conds)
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
