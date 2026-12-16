"""User registration, settings and data deletion."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import plans
from app.core.security import generate_referral_code, is_valid_referral_code
from app.database.base import utcnow
from app.database.models import User
from app.database.repositories import chat_repo, user_repo
from app.localization import SUPPORTED_LANGUAGES

logger = logging.getLogger(__name__)

ACTIVITY_TOUCH_INTERVAL = timedelta(minutes=5)
# New users start in this language (no language step); they change it in Settings.
DEFAULT_START_LANGUAGE = "en"


def start_language(telegram_code: str | None) -> str:
    """v22 (audit): the first language follows the person's Telegram app (uz / ru / en);
    anything else or unknown -> the English default as before."""
    code = (telegram_code or "").lower().split("-")[0]
    return code if code in SUPPORTED_LANGUAGES else DEFAULT_START_LANGUAGE


def _clip(value: str | None, limit: int) -> str | None:
    if not isinstance(value, str):
        return None
    value = " ".join(value.split())
    return value[:limit] or None


async def _unique_referral_code(session: AsyncSession) -> str:
    for _ in range(10):
        code = generate_referral_code()
        if not await user_repo.referral_code_exists(session, code):
            return code
    raise RuntimeError("could not generate a unique referral code")


async def get_or_create(
    session: AsyncSession,
    telegram_id: int,
    username: str | None,
    referral_payload: str | None = None,
    *,
    first_name: str | None = None,
    last_name: str | None = None,
    language: str | None = None,
    is_premium: bool | None = None,
    sync_names: bool = False,
) -> tuple[User, bool]:
    """Return (user, created). Safe against two concurrent /start updates.

    With ``sync_names`` the public Telegram account fields (first/last name,
    client language, Telegram Premium flag) are stored as well; they are only
    shown to admins.
    """
    names = {
        "tg_first_name": _clip(first_name, 64),
        "tg_last_name": _clip(last_name, 64),
        "tg_language": _clip(language, 8),
        "tg_premium": is_premium,
    }
    user = await user_repo.get_by_telegram_id(session, telegram_id)
    if user is not None:
        changed = False
        if user.username != username:
            user.username = username
            changed = True
        if sync_names:
            for field, value in names.items():
                if getattr(user, field) != value:
                    setattr(user, field, value)
                    changed = True
        if changed:
            await session.commit()
        return user, False

    referred_by_id = None
    ask_token = None
    if referral_payload and referral_payload.startswith("ref_"):
        code = referral_payload[4:]
        if is_valid_referral_code(code):
            referrer = await user_repo.get_by_referral_code(session, code)
            if referrer is not None:
                referred_by_id = referrer.id
    elif referral_payload and referral_payload.startswith("q_"):
        # v24.1: a new person who came through someone's "anonymous questions" link is their
        # invited friend (the usual referral reward once they register)
        from app.services import ask_service

        link = await ask_service.by_token(session, referral_payload[2:])
        if link is not None:
            referred_by_id, ask_token = link.user_id, link.token

    user = User(
        telegram_id=telegram_id,
        username=username,
        referral_code=await _unique_referral_code(session),
        referred_by_id=referred_by_id,
        **(names if sync_names else {}),
    )
    session.add(user)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        existing = await user_repo.get_by_telegram_id(session, telegram_id)
        if existing is None:
            raise
        return existing, False
    logger.info("new user registered id=%s referred_by=%s", user.id, referred_by_id)
    if ask_token is not None:
        from app.services import ask_service

        await ask_service.count_joined(session, ask_token)
    if referred_by_id is not None:
        from app.services import rewards_service

        await rewards_service.register_referral(session, user)
    return user, True


async def set_language(session: AsyncSession, user: User, language: str) -> None:
    if language not in SUPPORTED_LANGUAGES:
        raise ValueError(f"unsupported language {language!r}")
    user.language = language
    await session.commit()


async def accept_terms(session: AsyncSession, user: User) -> None:
    if user.terms_accepted_at is None:
        user.terms_accepted_at = utcnow()
        await session.commit()


async def touch_activity(session: AsyncSession, user: User, via_bot: bool = True) -> None:
    now = utcnow()
    changed = False
    if now - user.last_active_at > ACTIVITY_TOUCH_INTERVAL:
        user.last_active_at = now
        changed = True
    if via_bot and user.bot_blocked:  # the user is writing to us again -> reachable
        user.bot_blocked = False
        changed = True
    if changed:
        await session.commit()


NOTIFY_FIELDS = ("notify_comments", "notify_matches", "notify_system")
# Premium-only switches: turning one ON needs Premium; they are honoured only while Premium lasts.
PREMIUM_FIELDS = ("hide_read", "hide_typing", "same_language", "show_premium_badge")
SETTING_DEFAULTS = {
    "notify_comments": True,
    "notify_matches": True,
    "notify_system": True,
    "hide_read": False,
    "hide_typing": False,
    "same_language": False,
    "show_premium_badge": True,
}


@dataclass(slots=True, frozen=True)
class ChatPrefs:
    """What the chat hub needs about a user; premium switches already AND-ed with Premium."""

    language: str | None
    premium_until: datetime | None
    premium: bool
    hide_read: bool
    hide_typing: bool
    same_language: bool
    badge: bool
    tier: str = "free"  # v17 paid tier while paid time is left (app.core.plans)

    def tier_now(self) -> str:
        return self.tier if self.active(True) else "free"

    def active(self, flag: bool) -> bool:
        # Re-check expiry at use time: a cached ON switch stops working when Premium ends.
        if not (flag and self.premium):
            return False
        return self.premium_until is None or self.premium_until > utcnow()


def _settings_dict(row, user: User) -> dict:
    values = {name: (getattr(row, name) if row is not None else default) for name, default in SETTING_DEFAULTS.items()}
    values["premium"] = user.has_premium()
    values.update(_design_view(row, user))
    return values


# ------------------------------------------------------------------ v10 designs

# "minimal": flat, no blur, no endless animations - light on every phone (the default).
# The others are Premium: "glass" (the v9 Liquid Glass look) and "amoled" (pure black).
FREE_DESIGN = "minimal"
DESIGNS = (FREE_DESIGN, "glass", "amoled")


def _design_view(row, user: User) -> dict:
    chosen = row.design if row is not None and row.design in DESIGNS else FREE_DESIGN
    locked = bool(row is not None and row.design_locked)
    # Premium ended or staff locked the person: the app shows "minimal" (the choice is kept).
    effective = chosen if user.has_premium() and not locked else FREE_DESIGN
    return {"design": effective, "design_chosen": chosen, "design_locked": locked, "designs": list(DESIGNS)}


async def _settings_row(session: AsyncSession, user_id: int):
    from app.database.models import UserSettings

    row = await session.get(UserSettings, user_id)
    if row is None:
        row = UserSettings(user_id=user_id, **SETTING_DEFAULTS)
        session.add(row)
    return row


async def design_of(session: AsyncSession, user: User) -> dict:
    from app.database.models import UserSettings

    return _design_view(await session.get(UserSettings, user.id), user)


async def set_design(session: AsyncSession, user: User, design: str) -> dict:
    """Pick a design. Anything but "minimal" needs Premium; a staff lock allows only "minimal"."""
    from app.services.errors import ServiceError

    if design not in DESIGNS:
        raise ServiceError("invalid")
    row = await _settings_row(session, user.id)
    if design != FREE_DESIGN:
        if row.design_locked:
            raise ServiceError("design_locked", 403)
        if not user.has_premium():
            raise ServiceError("premium_required", 402)
    row.design = design
    await session.commit()
    return _design_view(row, user)


async def lock_design(session: AsyncSession, user: User, locked: bool) -> dict:
    """Staff: put a person on "minimal" (locked) or let them choose again."""
    row = await _settings_row(session, user.id)
    row.design_locked = bool(locked)
    if locked:
        row.design = FREE_DESIGN
    await session.commit()
    return _design_view(row, user)


async def reset_all_designs(session: AsyncSession) -> int:
    """Staff: everyone back to "minimal" (Premium people may pick again). -> rows changed."""
    from sqlalchemy import update

    from app.database.models import UserSettings

    result = await session.execute(
        update(UserSettings).where(UserSettings.design != FREE_DESIGN).values(design=FREE_DESIGN)
    )
    await session.commit()
    return int(result.rowcount or 0)


async def get_notify_settings(session: AsyncSession, user: User) -> dict:
    from app.database.models import UserSettings

    return _settings_dict(await session.get(UserSettings, user.id), user)


async def update_notify_settings(session: AsyncSession, user: User, values: dict) -> dict:
    """Update notification and Premium privacy switches. Enabling a Premium switch without Premium -> 402."""
    from app.database.models import UserSettings
    from app.services.errors import ServiceError

    for name in PREMIUM_FIELDS:
        # show_premium_badge defaults to ON, so only the other three are gated on enable.
        if name != "show_premium_badge" and values.get(name) is True and not user.has_premium():
            raise ServiceError("premium_required", 402)
    row = await session.get(UserSettings, user.id)
    if row is None:
        row = UserSettings(user_id=user.id, **SETTING_DEFAULTS)
        session.add(row)
    for name in SETTING_DEFAULTS:
        if isinstance(values.get(name), bool):
            setattr(row, name, values[name])
    await session.commit()
    return _settings_dict(row, user)


async def chat_prefs(session: AsyncSession, user_id: int) -> ChatPrefs | None:
    from app.database.models import UserSettings

    user = await user_repo.get_by_id(session, user_id)
    if user is None:
        return None
    row = await session.get(UserSettings, user_id)
    get = lambda name: getattr(row, name) if row is not None else SETTING_DEFAULTS[name]  # noqa: E731
    return ChatPrefs(
        language=user.language,
        premium_until=user.premium_until,
        premium=user.has_premium(),
        hide_read=get("hide_read"),
        hide_typing=get("hide_typing"),
        same_language=get("same_language"),
        badge=get("show_premium_badge"),
        tier=plans.tier_of(user),
    )


async def list_blocked(session: AsyncSession, user: User) -> list[dict]:
    """People this user blocked. Anonymous: only the block id and date are shown."""
    from sqlalchemy import select

    from app.database.models import BlockedUser

    rows = await session.execute(
        select(BlockedUser).where(BlockedUser.blocker_id == user.id).order_by(BlockedUser.created_at.desc()).limit(200)
    )
    return [{"id": b.id, "created": b.created_at.isoformat()} for b in rows.scalars()]


async def unblock(session: AsyncSession, user: User, block_id: int) -> None:
    from app.database.models import BlockedUser
    from app.services.errors import ServiceError

    block = await session.get(BlockedUser, block_id)
    if block is None or block.blocker_id != user.id:
        raise ServiceError("not_found", 404)
    await session.delete(block)
    await session.commit()


async def mark_bot_blocked(session: AsyncSession, user_id: int) -> None:
    user = await user_repo.get_by_id(session, user_id)
    if user is not None and not user.bot_blocked:
        user.bot_blocked = True
        await chat_repo.remove_from_queue(session, user_id)
        await session.commit()


async def delete_user(session: AsyncSession, user: User) -> None:
    """Delete the user row. Caller must end the active chat first.

    Cascades: queue entry, blocks. SET NULL: matches, reports, admin logs.
    """
    from sqlalchemy import update

    from app.database.models import Poll, Post, PostComment

    user_id = user.id
    await chat_repo.remove_from_queue(session, user_id)
    from app.services import chat_service

    await chat_service.end_all_matches(session, user_id, chat_service.EndReason.DELETED)
    # Content is removed with the account (it would otherwise stay anonymous).
    await session.execute(update(Post).where(Post.author_id == user_id).values(status="deleted"))
    await session.execute(update(Poll).where(Poll.author_id == user_id).values(status="deleted"))
    await session.execute(update(PostComment).where(PostComment.author_id == user_id).values(status="deleted"))
    await session.delete(user)
    await session.commit()
    logger.info("user id=%s deleted their data", user_id)
