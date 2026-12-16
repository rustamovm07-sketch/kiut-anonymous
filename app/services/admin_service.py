"""Admin panel logic: roles (RBAC), dashboard, users, reports, ads, broadcasts, logs.

Roles:
* admin     - ADMIN_IDS from .env (always) or users.role = "admin";
* moderator - users.role = "moderator": content queue, reports, users, temporary bans;
* user      - no access.
Every action that changes something is written to admin_logs.
"""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import asdict, dataclass
from datetime import timedelta

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core import plans
from app.core.config import Settings
from app.core.text import clean_text, tashkent_date, tashkent_day_start
from app.database.base import utcnow
from app.database.models import (
    REPORT_OPEN,
    TARGET_CHAT_PARTNER,
    TARGET_PROFILE,
    AdminLog,
    AppConfig,
    AnonymousMatch,
    Advertisement,
    Broadcast,
    DatingProfile,
    Payment,
    TimetableEntry,
    Poll,
    Post,
    PostComment,
    Report,
    User,
    UserProfile,
)
from app.database.repositories import report_repo, user_repo
from app.localization import SUPPORTED_LANGUAGES
from app.services import billing_service, content_service, moderation_service
from app.services.errors import ServiceError
from app.services.moderation_service import BanOutcome

logger = logging.getLogger(__name__)

ROLE_USER = "user"
ROLE_MODERATOR = "moderator"
ROLE_ADMIN = "admin"
# v21 narrow roles (least privilege) - none of them can open chats, users or Telegram data:
ROLE_ORGANIZER = "organizer"  # events only
ROLE_UNIVERSITY = "university"  # Student Voice cases + their statistics (only if the university agreed)
ROLE_UNI_VIEWER = "uni_viewer"  # Student Voice statistics only (aggregates, no texts)
ROLES = (ROLE_USER, ROLE_MODERATOR, ROLE_ADMIN, ROLE_ORGANIZER, ROLE_UNIVERSITY, ROLE_UNI_VIEWER)

# "identity": the public Telegram account data (first/last name, Telegram Premium flag) - staff
# already see the Telegram ID and @username; the name helps them answer support messages.
_MODERATOR_PERMS = frozenset({
    "stats", "moderate", "reports", "users", "ban", "message", "support", "identity", "growth",
    "design",  # v10: put a person on the light "minimal" design
    # v17 gave moderators the chat archive too; v23 (the owner's decision) takes it back: only
    # admins may open chats (history, live view, writing into them, ending them). Moderators
    # still give paid tiers (VIP...). Every use is written to admin_logs.
    "premium",
    # v21 campus: Student Voice cases and statistics, events, market / study moderation, news
    "voice", "voice_stats", "events", "market", "study", "news",
})
# v17 "cleanup": empty the server caches and delete stored photos / voice messages.
_ADMIN_PERMS = _MODERATOR_PERMS | {
    "ban_perm", "roles", "broadcast", "ads", "logs", "payments", "points", "announce", "cleanup",
    "chats",  # v23: admins only (see above)
    "quests",  # v23: bonus quests and their rewards (points / Premium / gifts) - admins only
    "mafia",  # v24: host the Mini App Mafia game (sees every role while not playing), group rewards
    "gift_all",  # v24: Premium days / points to everyone at once
    "security",  # v24: system health, protection counters, blocked addresses, recent errors
}
PERMISSIONS = {
    ROLE_USER: frozenset(), ROLE_MODERATOR: _MODERATOR_PERMS, ROLE_ADMIN: _ADMIN_PERMS,
    ROLE_ORGANIZER: frozenset({"events"}),
    ROLE_UNIVERSITY: frozenset({"voice", "voice_stats"}),
    ROLE_UNI_VIEWER: frozenset({"voice_stats"}),
}

BAN_DURATIONS = {"1d": timedelta(days=1), "7d": timedelta(days=7), "30d": timedelta(days=30), "perm": None}
SEGMENTS = ("all", "active_7d", "premium", "free", "lang_uz", "lang_ru", "lang_en")


def role_of(user: User | None, settings: Settings) -> str:
    if user is None:
        return ROLE_USER
    if user.telegram_id in settings.admin_id_set:
        return ROLE_ADMIN
    return user.role if user.role in ROLES else ROLE_USER


def can(user: User, settings: Settings, perm: str) -> bool:
    return perm in PERMISSIONS[role_of(user, settings)]


def require(user: User, settings: Settings, perm: str) -> None:
    if not can(user, settings, perm):
        raise ServiceError("forbidden", 403)


async def growth_stats(session: AsyncSession) -> dict:
    """v8 admin "Growth": live streaks and invite milestone gifts."""
    from app.database.models import ChatStreak, Referral, ReferralReward, REFERRAL_QUALIFIED

    today = tashkent_date(utcnow())
    alive = ChatStreak.last_day >= today - timedelta(days=1)
    live = await session.scalar(select(func.count(ChatStreak.id)).where(alive, ChatStreak.streak >= 1))
    longest = await session.scalar(select(func.max(ChatStreak.streak)).where(alive))
    best = await session.scalar(select(func.max(ChatStreak.best)))
    gifts = await session.scalar(select(func.count(ReferralReward.id)))
    gift_days = await session.scalar(select(func.coalesce(func.sum(ReferralReward.days), 0)))
    qualified = await session.scalar(select(func.count(Referral.id)).where(Referral.status == REFERRAL_QUALIFIED))
    invited = await session.scalar(select(func.count(Referral.id)))
    return {
        "streaks": {"live": int(live or 0), "longest": int(longest or 0), "best": int(best or 0)},
        "referrals": {"invited": int(invited or 0), "qualified": int(qualified or 0),
                      "gifts": int(gifts or 0), "gift_days": int(gift_days or 0)},
    }


# --------------------------------------------------------------- dashboard

async def dashboard(session: AsyncSession, online: int) -> dict:
    now = utcnow()
    base = await moderation_service.get_stats(session, now)

    async def scalar(stmt) -> int:
        return int(await session.scalar(stmt) or 0)

    week = now - timedelta(days=7)
    return {
        **asdict(base),
        "online": online,
        "active_7d": await scalar(select(func.count(User.id)).where(User.last_active_at >= week)),
        "premium": await scalar(
            select(func.count(User.id)).where(
                User.is_premium.is_(True), or_(User.premium_until.is_(None), User.premium_until > now)
            )
        ),
        "pending_content": await content_service.count_pending(session),
        "posts": await scalar(select(func.count(Post.id)).where(Post.status == "approved")),
        "polls": await scalar(select(func.count(Poll.id)).where(Poll.status == "approved")),
        "planner_users": await scalar(select(func.count(func.distinct(TimetableEntry.user_id)))),
        "revenue_30d": await billing_service.revenue(session, now - timedelta(days=30)),
        "revenue_total": await billing_service.revenue(session),
    }


TREND_DAYS = 14


async def trends(session: AsyncSession, days: int = TREND_DAYS) -> dict:
    """Per-day counts for the last `days` Tashkent days (oldest first).

    One small COUNT per day and metric keeps it portable between SQLite and PostgreSQL
    (no dialect-specific date functions) and cheap at university scale."""
    days = max(1, min(days, 31))
    today = tashkent_day_start(utcnow())
    starts = [today - timedelta(days=days - 1 - i) for i in range(days)]
    metrics = {
        "users": (User.id, User.created_at),
        "posts": (Post.id, Post.created_at),
        "chats": (AnonymousMatch.id, AnonymousMatch.started_at),
        "reports": (Report.id, Report.created_at),
    }
    series: dict[str, list[int]] = {}
    for name, (id_col, ts_col) in metrics.items():
        values = []
        for start in starts:
            end = start + timedelta(days=1)
            count = await session.scalar(select(func.count(id_col)).where(ts_col >= start, ts_col < end))
            values.append(int(count or 0))
        series[name] = values
    return {"days": [tashkent_date(s).isoformat() for s in starts], "series": series}


async def counts(session: AsyncSession) -> dict:
    """Badges for the admin entry point: work waiting for a moderator."""
    from app.services import support_service

    open_reports = await session.scalar(select(func.count(Report.id)).where(Report.status == REPORT_OPEN))
    return {
        "pending": await content_service.count_pending(session),
        "reports": int(open_reports or 0),
        "support": await support_service.count_open(session),
    }


# ------------------------------------------------------------------- users

async def find_users(session: AsyncSession, query: str) -> list[User]:
    query = query.strip()
    if not query:
        rows = await session.execute(select(User).order_by(User.created_at.desc()).limit(20))
        return list(rows.scalars())
    if query.lstrip("#").isdigit() and len(query) <= 20:
        number = int(query.lstrip("#"))
        rows = await session.execute(select(User).where(or_(User.id == number, User.telegram_id == number)))
        return list(rows.scalars())
    name = query.lstrip("@").lower()[:64]
    rows = await session.execute(
        select(User).where(func.lower(User.username).like(f"%{name}%")).order_by(User.id).limit(20)
    )
    return list(rows.scalars())


USER_FILTERS = ("all", "online", "premium", "new", "photo", "profile", "banned", "staff")
USERS_PAGE = 30


def _like(text: str) -> str:
    """LIKE pattern with the wildcards in the user's text escaped."""
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


async def list_users(
    session: AsyncSession,
    settings: Settings,
    *,
    query: str = "",
    filt: str = "all",
    offset: int = 0,
    limit: int = USERS_PAGE,
    online_ids: set[int] | None = None,
) -> dict:
    """Everyone who joined the bot, newest activity first, with their open profile.

    ``query`` matches #id / Telegram ID, @username, Telegram first/last name or the
    chat nickname. ``filt`` is one of USER_FILTERS."""
    now = utcnow()
    offset = max(0, offset)
    limit = max(1, min(limit, 100))
    conds = []
    query = (query or "").strip()[:64]
    if query:
        digits = query.lstrip("#")
        if digits.isdigit() and len(digits) <= 20:
            number = int(digits)
            conds.append(or_(User.id == number, User.telegram_id == number))
        else:
            pattern = _like(query.lstrip("@").lower())
            full_name = func.lower(func.coalesce(User.tg_first_name, "") + " " + func.coalesce(User.tg_last_name, ""))
            conds.append(or_(
                func.lower(User.username).like(pattern, escape="\\"),
                full_name.like(pattern, escape="\\"),
                func.lower(UserProfile.nickname).like(pattern, escape="\\"),
            ))
    filt = filt if filt in USER_FILTERS else "all"
    if filt == "online":
        conds.append(User.id.in_(online_ids or {-1}))
    elif filt == "premium":
        conds.append(and_(User.is_premium.is_(True), or_(User.premium_until.is_(None), User.premium_until > now)))
    elif filt == "new":
        conds.append(User.created_at >= now - timedelta(days=7))
    elif filt == "photo":
        conds.append(UserProfile.photo.is_not(None))
    elif filt == "profile":
        conds.append(and_(UserProfile.nickname.is_not(None), UserProfile.nickname != ""))
    elif filt == "banned":
        conds.append(and_(User.is_banned.is_(True), or_(User.ban_until.is_(None), User.ban_until > now)))
    elif filt == "staff":
        staff_ids = settings.admin_id_set
        conds.append(or_(User.role.in_(ROLES[1:]), User.telegram_id.in_(staff_ids or {-1})))

    base = select(User, UserProfile).outerjoin(UserProfile, UserProfile.user_id == User.id)
    count_stmt = select(func.count(User.id)).select_from(User).outerjoin(UserProfile, UserProfile.user_id == User.id)
    if conds:
        base = base.where(*conds)
        count_stmt = count_stmt.where(*conds)
    total = int(await session.scalar(count_stmt) or 0)
    rows = await session.execute(
        base.order_by(User.last_active_at.desc(), User.id.desc()).offset(offset).limit(limit)
    )
    pairs = list(rows.all())
    return {
        "pairs": pairs,
        "total": total,
        "next": offset + limit if offset + limit < total else None,
    }


def profile_brief(profile: UserProfile | None) -> dict | None:
    """The open chat profile as staff see it (whatever the person chose to show)."""
    if profile is None:
        return None
    from app.services import profile_service

    return {
        "nickname": profile.nickname or None,
        "avatar": profile.avatar,
        "color": profile.color,
        "photo": profile_service.photo_url(profile),
        "gender": profile.gender,
        "course": profile.course,
        "faculty": profile.faculty,
        "bio": profile.bio or None,
        "status": profile.status or None,
        "interests": profile_service.interests_of(profile),
        "incognito": profile.incognito,
        "visible_online": profile.visible_online,
        "open_chats": profile.open_chats,
        "rating_up": profile.rating_up,
        "rating_down": profile.rating_down,
        "views": profile.views,
        "completeness": profile_service.completeness(profile),
    }


def telegram_info(user: User) -> dict:
    """Public Telegram account data (admins only): what Telegram shares with every bot."""
    name = " ".join(part for part in (user.tg_first_name, user.tg_last_name) if part) or None
    return {
        "first_name": user.tg_first_name,
        "last_name": user.tg_last_name,
        "full_name": name,
        "language": user.tg_language,
        "premium": user.tg_premium,
    }


def user_card(
    user: User,
    settings: Settings,
    profile: UserProfile | None = None,
    *,
    identity: bool = False,
    presence: str | None = None,
) -> dict:
    card = _user_card(user, settings)
    card["profile"] = profile_brief(profile)
    card["presence"] = presence
    card["telegram"] = telegram_info(user) if identity else None
    return card


def _user_card(user: User, settings: Settings) -> dict:
    return {
        "id": user.id,
        "telegram_id": user.telegram_id,
        "username": user.username,
        "language": user.language,
        "role": role_of(user, settings),
        "role_locked": user.telegram_id in settings.admin_id_set,
        "created": user.created_at.isoformat(),
        "last_active": user.last_active_at.isoformat(),
        "chats": user.chats_count,
        "messages": user.messages_sent,
        "points": user.points,
        "premium": user.has_premium(),
        "premium_until": user.premium_until.isoformat() if user.premium_until else None,
        "tier": plans.tier_of(user),  # v17
        "banned": user.is_banned_now(),
        "ban_until": user.ban_until.isoformat() if user.ban_until else None,
        "ban_reason": user.ban_reason,
        "bot_blocked": user.bot_blocked,
        "registered": user.is_registered,
    }


async def user_details(
    session: AsyncSession, settings: Settings, admin: User, target: User, presence: str | None = None
) -> dict:
    from app.services import profile_service

    profile = await profile_service.get_profile(session, target.id)
    reports_against = await session.scalar(select(func.count(Report.id)).where(Report.reported_id == target.id))
    posts = await session.scalar(select(func.count(Post.id)).where(Post.author_id == target.id))
    recent_posts = await session.execute(
        select(Post).where(Post.author_id == target.id).order_by(Post.created_at.desc()).limit(5)
    )
    recent_reports = await session.execute(
        select(Report).where(Report.reported_id == target.id).order_by(Report.created_at.desc()).limit(5)
    )
    report_repo.add_admin_log(session, admin.telegram_id, "view_user", target.id)
    await session.commit()
    referrals = await session.scalar(select(func.count(User.id)).where(User.referred_by_id == target.id))
    from app.database.repositories import chat_repo
    from app.services import user_service

    return {
        **user_card(target, settings, profile, identity=can(admin, settings, "identity"), presence=presence),
        "design": await user_service.design_of(session, target),  # v10
        "active_chats": await chat_repo.count_active(session, target.id),
        "referrals": int(referrals or 0),
        "reports_against": int(reports_against or 0),
        "posts": int(posts or 0),
        "recent_posts": [
            {"id": p.id, "kind": p.kind, "status": p.status, "text": p.text[:160], "created": p.created_at.isoformat()}
            for p in recent_posts.scalars()
        ],
        "recent_reports": [
            {"id": r.id, "reason": r.reason, "target_type": r.target_type, "status": r.status,
             "created": r.created_at.isoformat()}
            for r in recent_reports.scalars()
        ],
    }


async def get_target(session: AsyncSession, user_id: int) -> User:
    target = await user_repo.get_by_id(session, user_id)
    if target is None:
        raise ServiceError("not_found", 404)
    return target


def _protect(admin: User, target: User, settings: Settings) -> None:
    if target.id == admin.id:
        raise ServiceError("self", 409)
    if role_of(target, settings) == ROLE_ADMIN and role_of(admin, settings) != ROLE_ADMIN:
        raise ServiceError("forbidden", 403)
    if target.telegram_id in settings.admin_id_set:
        raise ServiceError("forbidden", 403)


async def ban(
    session: AsyncSession, settings: Settings, admin: User, target: User, duration: str, reason: str
) -> BanOutcome:
    if duration not in BAN_DURATIONS:
        raise ServiceError("invalid")
    require(admin, settings, "ban_perm" if duration in ("perm", "30d") else "ban")
    _protect(admin, target, settings)
    reason = clean_text(reason, 255)[:255] or "admin"
    return await moderation_service.ban_user(session, target, BAN_DURATIONS[duration], reason, admin.telegram_id)


async def unban(session: AsyncSession, settings: Settings, admin: User, target: User) -> None:
    require(admin, settings, "ban")
    await moderation_service.unban_user(session, target, admin.telegram_id)


async def set_premium(session: AsyncSession, settings: Settings, admin: User, target: User, days: int,
                      tier: str = "premium") -> None:
    """Give (days 1..3650) or take away (days 0) paid time. v17: any tier, VIP included."""
    require(admin, settings, "premium")
    if days == 0:
        await billing_service.revoke_premium(session, target)
        action = "premium_revoke"
    elif 1 <= days <= 3650 and plans.valid(tier):
        await billing_service.admin_grant(session, target, days, tier)
        action = "premium_grant"
    else:
        raise ServiceError("invalid")
    report_repo.add_admin_log(session, admin.telegram_id, action, target.id, f"days={days} tier={tier}")
    await session.commit()


async def set_role(session: AsyncSession, settings: Settings, admin: User, target: User, role: str) -> None:
    require(admin, settings, "roles")
    if role not in ROLES:
        raise ServiceError("invalid")
    _protect(admin, target, settings)
    target.role = role
    report_repo.add_admin_log(session, admin.telegram_id, "set_role", target.id, role)
    await session.commit()


# ----------------------------------------------------------------- reports

async def list_reports(session: AsyncSession, limit: int = 30) -> list[dict]:
    rows = await session.execute(
        select(Report).where(Report.status == REPORT_OPEN).order_by(Report.created_at.desc()).limit(limit)
    )
    result = []
    for report in rows.scalars():
        preview = None
        target_status = None
        if report.target_type == TARGET_PROFILE:
            profile = await session.get(DatingProfile, report.target_id or 0)
            if profile is not None:
                preview = f"{profile.nickname}, {profile.age}\n{profile.interests}\n{profile.bio}".strip()
                target_status = "hidden" if profile.is_hidden else "visible"
        elif report.target_type != TARGET_CHAT_PARTNER:
            target = await content_service.get_report_target(session, report)
            if target is not None:
                preview = getattr(target, "text", None) or getattr(target, "question", None)
                target_status = target.status
        against = await session.scalar(
            select(func.count(Report.id)).where(Report.reported_id == report.reported_id)
        ) if report.reported_id else 0
        result.append(
            {
                "id": report.id,
                "target_type": report.target_type,
                "target_id": report.target_id,
                "reason": report.reason,
                "reported_id": report.reported_id,
                "reporter_id": report.reporter_id,
                "match_id": report.match_id,
                "created": report.created_at.isoformat(),
                "preview": preview,
                "target_status": target_status,
                "reports_against_user": int(against or 0),
            }
        )
    return result


REPORT_ACTIONS = ("dismiss", "remove", "1d", "7d", "perm")


async def resolve_report(
    session: AsyncSession, settings: Settings, admin: User, report_id: int, action: str
) -> BanOutcome | None:
    """dismiss | remove (content) | 1d / 7d / perm (ban the reported user, removing content too)."""
    require(admin, settings, "reports")
    if action not in REPORT_ACTIONS:
        raise ServiceError("invalid")
    if action == "perm":
        require(admin, settings, "ban_perm")
    report = await report_repo.get(session, report_id)
    if report is None or report.status != REPORT_OPEN:
        raise ServiceError("gone", 409)

    if report.target_type == TARGET_CHAT_PARTNER:
        if action == "remove":
            raise ServiceError("invalid")
        result = await moderation_service.resolve_report(session, report_id, action, admin.telegram_id)
        return result[1] if result else None

    content_action = "dismiss" if action == "dismiss" else "remove"
    if report.target_type == TARGET_PROFILE:
        profile = await session.get(DatingProfile, report.target_id or 0)
        if profile is not None and content_action == "remove":
            profile.is_hidden = True
        await session.execute(
            update(Report)
            .where(Report.target_type == TARGET_PROFILE, Report.target_id == report.target_id, Report.status == REPORT_OPEN)
            .values(
                status="dismissed" if content_action == "dismiss" else "resolved",
                resolved_at=utcnow(),
                resolved_by=admin.telegram_id,
                resolution=action,
            )
        )
    else:
        await content_service.resolve_content_reports(session, report, content_action, admin.telegram_id)
    report_repo.add_admin_log(
        session, admin.telegram_id, f"report_{action}", report.reported_id, f"{report.target_type} #{report.target_id}"
    )
    await session.commit()

    if action in BAN_DURATIONS and report.reported_id is not None:
        target = await user_repo.get_by_id(session, report.reported_id)
        if target is not None and not target.is_banned_now() and target.telegram_id not in settings.admin_id_set:
            return await moderation_service.ban_user(
                session, target, BAN_DURATIONS[action], f"report #{report.id}: {report.reason}", admin.telegram_id
            )
    return None


# --------------------------------------------------------- content queue

async def moderate(
    session: AsyncSession, settings: Settings, admin: User, target: str, item_id: int, approve: bool, reason: str = ""
):
    require(admin, settings, "moderate")
    obj = await content_service.moderate(session, target, item_id, approve, admin.telegram_id, clean_text(reason, 255))
    if obj is None:
        raise ServiceError("gone", 409)
    return obj


async def remove_comment(session: AsyncSession, settings: Settings, admin: User, comment_id: int) -> None:
    require(admin, settings, "moderate")
    comment = await session.get(PostComment, comment_id)
    if comment is None:
        raise ServiceError("not_found", 404)
    if comment.status == "visible":
        await session.execute(
            update(Post).where(Post.id == comment.post_id).values(comments_count=Post.comments_count - 1)
        )
    comment.status = "deleted"
    report_repo.add_admin_log(session, admin.telegram_id, "comment_remove", comment.author_id, f"comment #{comment.id}")
    await session.commit()


async def remove_post(session: AsyncSession, settings: Settings, admin: User, post_id: int) -> None:
    require(admin, settings, "moderate")
    post = await session.get(Post, post_id)
    if post is None:
        raise ServiceError("not_found", 404)
    post.status = "deleted"
    report_repo.add_admin_log(session, admin.telegram_id, "post_remove", post.author_id, f"post #{post.id}")
    await session.commit()


# --------------------------------------------------------------------- ads

def ad_card(ad: Advertisement) -> dict:
    return {
        "id": ad.id,
        "title": ad.title,
        "text": ad.text,
        "url": ad.url,
        "active": ad.is_active,
        "impressions": ad.impressions,
        "clicks": ad.clicks,
        "created": ad.created_at.isoformat(),
    }


async def list_ads(session: AsyncSession) -> list[Advertisement]:
    return list((await session.execute(select(Advertisement).order_by(Advertisement.id.desc()).limit(100))).scalars())


async def create_ad(session: AsyncSession, settings: Settings, admin: User, data: dict) -> Advertisement:
    require(admin, settings, "ads")
    title = clean_text(data.get("title"), 80)
    text = clean_text(data.get("text"), 300)
    url = (data.get("url") or "").strip() or None
    if not 2 <= len(title) <= 80 or not 2 <= len(text) <= 300:
        raise ServiceError("invalid")
    if url is not None and (not url.startswith("https://") or len(url) > 255 or " " in url):
        raise ServiceError("ad_url")
    ad = Advertisement(title=title, text=text, url=url, is_active=bool(data.get("active", True)), created_by=admin.telegram_id)
    session.add(ad)
    report_repo.add_admin_log(session, admin.telegram_id, "ad_create", None, title)
    await session.commit()
    return ad


async def update_ad(session: AsyncSession, settings: Settings, admin: User, ad_id: int, active: bool | None, delete: bool) -> None:
    require(admin, settings, "ads")
    ad = await session.get(Advertisement, ad_id)
    if ad is None:
        raise ServiceError("not_found", 404)
    if delete:
        await session.delete(ad)
        report_repo.add_admin_log(session, admin.telegram_id, "ad_delete", None, f"ad #{ad_id}")
    elif active is not None:
        ad.is_active = active
        report_repo.add_admin_log(session, admin.telegram_id, "ad_toggle", None, f"ad #{ad_id} active={active}")
    await session.commit()


async def pick_ad(session: AsyncSession) -> Advertisement | None:
    ad = await session.scalar(
        select(Advertisement).where(Advertisement.is_active.is_(True)).order_by(func.random()).limit(1)
    )
    if ad is not None:
        await session.execute(
            update(Advertisement).where(Advertisement.id == ad.id).values(impressions=Advertisement.impressions + 1)
        )
        await session.commit()
    return ad


async def click_ad(session: AsyncSession, ad_id: int) -> str | None:
    ad = await session.get(Advertisement, ad_id)
    if ad is None or not ad.is_active or not ad.url:
        return None
    await session.execute(update(Advertisement).where(Advertisement.id == ad.id).values(clicks=Advertisement.clicks + 1))
    await session.commit()
    return ad.url


# --------------------------------------------------------------- broadcast

def _segment_filter(segment: str, now):
    not_banned = or_(User.is_banned.is_(False), (User.ban_until.is_not(None)) & (User.ban_until <= now))
    conditions = [User.bot_blocked.is_(False), User.terms_accepted_at.is_not(None), not_banned]
    if segment == "active_7d":
        conditions.append(User.last_active_at >= now - timedelta(days=7))
    elif segment == "premium":
        conditions.append(User.is_premium.is_(True))
        conditions.append(or_(User.premium_until.is_(None), User.premium_until > now))
    elif segment == "free":
        conditions.append(
            or_(User.is_premium.is_(False), (User.premium_until.is_not(None)) & (User.premium_until <= now))
        )
    elif segment.startswith("lang_"):
        conditions.append(User.language == segment[5:])
    return conditions


async def segment_size(session: AsyncSession, segment: str) -> int:
    if segment not in SEGMENTS:
        raise ServiceError("invalid")
    return int(await session.scalar(select(func.count(User.id)).where(*_segment_filter(segment, utcnow()))) or 0)


async def create_broadcast(session: AsyncSession, settings: Settings, admin: User, segment: str, texts: dict,
                           button: str = "") -> Broadcast:
    require(admin, settings, "broadcast")
    if segment not in SEGMENTS:
        raise ServiceError("invalid")
    cleaned = broadcast_texts(texts)
    button = broadcast_button(button)
    running = await session.scalar(select(Broadcast.id).where(Broadcast.status == "running"))
    if running is not None:
        raise ServiceError("broadcast_running", 409)
    total = await segment_size(session, segment)
    broadcast = Broadcast(
        admin_telegram_id=admin.telegram_id, segment=segment, texts=json.dumps(cleaned, ensure_ascii=False), total=total,
        button=button,
    )
    session.add(broadcast)
    report_repo.add_admin_log(session, admin.telegram_id, "broadcast", None,
                              f"segment={segment} total={total} button={button or '-'}")
    await session.commit()
    return broadcast


# v24: an optional button under a broadcast: "" none, "app" the app, else the part of the app (?go=)
BROADCAST_BUTTONS = ("", "app", "mafia", "quests", "premium", "planner", "campus", "events")


def broadcast_texts(texts: object) -> dict[str, str]:
    if not isinstance(texts, dict):
        raise ServiceError("invalid")
    cleaned = {}
    for lang in SUPPORTED_LANGUAGES:
        text = clean_text(texts.get(lang, ""), 3500)
        if len(text) > 3500:
            raise ServiceError("too_long")
        if text:
            cleaned[lang] = text
    if not cleaned:
        raise ServiceError("too_short")
    return cleaned


def broadcast_button(button: object) -> str:
    value = str(button or "")
    if value not in BROADCAST_BUTTONS:
        raise ServiceError("invalid")
    return value


def broadcast_markup(settings: Settings, lang: str, button: str):
    """The "Open" button under a broadcast (None when there is none or no Mini App URL)."""
    if not button or not settings.webapp_url:
        return None
    from app.bot.keyboards import inline

    return inline.open_app(lang, inline.app_url(settings.webapp_url, None if button == "app" else button))


async def test_broadcast(bot, session: AsyncSession, settings: Settings, admin: User, texts: object, button: object) -> bool:
    """v24: send the broadcast to the admin only, exactly as people will get it (text as typed)."""
    from app.bot.utils import safe_send

    require(admin, settings, "broadcast")
    cleaned = broadcast_texts(texts)
    button = broadcast_button(button)
    lang = admin.language if admin.language in cleaned else next(iter(cleaned))
    return await safe_send(bot, session, admin, cleaned[lang], parse_mode=None,
                           reply_markup=broadcast_markup(settings, admin.language or lang, button))


def broadcast_card(b: Broadcast) -> dict:
    return {
        "id": b.id,
        "segment": b.segment,
        "status": b.status,
        "total": b.total,
        "sent": b.sent,
        "failed": b.failed,
        "created": b.created_at.isoformat(),
        "finished": b.finished_at.isoformat() if b.finished_at else None,
        "languages": sorted(json.loads(b.texts).keys()),
        "button": b.button or "",
    }


async def list_broadcasts(session: AsyncSession) -> list[Broadcast]:
    return list((await session.execute(select(Broadcast).order_by(Broadcast.id.desc()).limit(20))).scalars())


async def run_broadcast(bot, session_factory: async_sessionmaker[AsyncSession], broadcast_id: int, rate: int,
                        settings: Settings | None = None) -> None:
    """Send a broadcast in the background, ~`rate` messages per second.

    Text goes in the user's language, falling back to uz -> ru -> en. Sent
    without HTML parsing so admin text is shown exactly as typed. v24: with the
    optional "Open" button (in the person's language).
    """
    from app.bot.utils import safe_send  # bot layer import kept local

    delay = 1 / max(1, rate)
    last_id = 0
    status = "failed"
    markups: dict[str, object] = {}
    try:
        async with session_factory() as session:
            broadcast = await session.get(Broadcast, broadcast_id)
            if broadcast is None:
                return
            texts: dict[str, str] = json.loads(broadcast.texts)
            segment = broadcast.segment
            button = broadcast.button or ""

        def markup_for(lang: str):
            if not button or settings is None:
                return None
            if lang not in markups:
                markups[lang] = broadcast_markup(settings, lang, button)
            return markups[lang]

        fallback = next(texts[lang] for lang in ("uz", "ru", "en") if lang in texts)
        sent = failed = 0
        while True:
            async with session_factory() as session:
                rows = await session.execute(
                    select(User)
                    .where(User.id > last_id, *_segment_filter(segment, utcnow()))
                    .order_by(User.id)
                    .limit(200)
                )
                users = list(rows.scalars())
                if not users:
                    break
                for user in users:
                    last_id = user.id
                    text = texts.get(user.language or "", fallback)
                    ok = await safe_send(bot, session, user, text, parse_mode=None,
                                         reply_markup=markup_for(user.language or "uz"))
                    sent += ok
                    failed += not ok
                    await asyncio.sleep(delay)
                await session.execute(
                    update(Broadcast).where(Broadcast.id == broadcast_id).values(sent=sent, failed=failed)
                )
                await session.commit()
        status = "done"
    except asyncio.CancelledError:
        status = "cancelled"
        raise
    except Exception:
        logger.exception("broadcast id=%s failed", broadcast_id)
        status = "failed"
    finally:
        async with session_factory() as session:
            await session.execute(
                update(Broadcast).where(Broadcast.id == broadcast_id).values(status=status, finished_at=utcnow())
            )
            await session.commit()
        logger.info("broadcast id=%s finished: %s", broadcast_id, status)


async def fail_stale_broadcasts(session: AsyncSession) -> None:
    """On startup: a broadcast left 'running' by a previous process will not continue."""
    await session.execute(
        update(Broadcast).where(Broadcast.status == "running").values(status="interrupted", finished_at=utcnow())
    )
    await session.commit()


# --------------------------------------------------------------------- logs

async def list_logs(session: AsyncSession, limit: int = 50, query: str = "", before: int | None = None) -> list[dict]:
    """v24: search (action / details / admin or target id) and "load more" (ids before `before`)."""
    stmt = select(AdminLog)
    query = (query or "").strip()[:64]
    if query:
        like = _like(query)
        conds = [AdminLog.action.ilike(like, escape="\\"), AdminLog.details.ilike(like, escape="\\")]
        if query.lstrip("#").isdigit():
            number = int(query.lstrip("#"))
            conds += [AdminLog.admin_telegram_id == number, AdminLog.target_user_id == number]
        stmt = stmt.where(or_(*conds))
    if before:
        stmt = stmt.where(AdminLog.id < before)
    rows = await session.execute(stmt.order_by(AdminLog.id.desc()).limit(max(1, min(limit, 200))))
    return [
        {
            "id": log.id,
            "admin": log.admin_telegram_id,
            "action": log.action,
            "target": log.target_user_id,
            "details": log.details,
            "created": log.created_at.isoformat(),
        }
        for log in rows.scalars()
    ]


# ---------------------------------------------------------------- payments

async def list_payments(session: AsyncSession, limit: int = 50) -> dict:
    rows = await session.execute(select(Payment).order_by(Payment.id.desc()).limit(limit))
    month_ago = utcnow() - timedelta(days=30)
    paid_30d = await session.scalar(
        select(func.count(Payment.id)).where(Payment.status == "paid", Payment.created_at >= month_ago)
    )
    return {
        "items": [
            {
                "id": p.id,
                "user_id": p.user_id,
                "provider": p.provider,
                "product": p.product,
                "amount": p.amount,
                "currency": p.currency,
                "status": p.status,
                "created": p.created_at.isoformat(),
            }
            for p in rows.scalars()
        ],
        "revenue_total": await billing_service.revenue(session),
        "revenue_30d": await billing_service.revenue(session, since=month_ago),
        "count_30d": int(paid_30d or 0),
    }


# ------------------------------------------------- direct user management

MESSAGE_MAX = 1000
POINTS_LIMIT = 100_000


async def log_message(session: AsyncSession, settings: Settings, admin: User, target: User, text: str) -> str:
    """Validate and log a staff message to a user; the caller sends it through the bot."""
    require(admin, settings, "message")
    text = clean_text(text, MESSAGE_MAX)
    if not text:
        raise ServiceError("empty")
    if len(text) > MESSAGE_MAX:
        raise ServiceError("too_long")
    if target.bot_blocked:
        raise ServiceError("bot_blocked", 409)
    report_repo.add_admin_log(session, admin.telegram_id, "message_user", target.id, text[:200])
    await session.commit()
    return text


async def adjust_points(session: AsyncSession, settings: Settings, admin: User, target: User, delta: int) -> int:
    require(admin, settings, "points")
    if delta == 0 or abs(delta) > POINTS_LIMIT:
        raise ServiceError("invalid")
    before = target.points
    target.points = max(0, before + delta)
    report_repo.add_admin_log(session, admin.telegram_id, "points_adjust", target.id, f"{before} -> {target.points}")
    await session.commit()
    return target.points


# ------------------------------------------------------ v10 design control


async def set_design_lock(session: AsyncSession, settings: Settings, admin: User, target: User, locked: bool) -> dict:
    """One tap: put a person on the light "minimal" design (locked) or let them choose again."""
    from app.services import user_service

    require(admin, settings, "design")
    view = await user_service.lock_design(session, target, locked)
    report_repo.add_admin_log(session, admin.telegram_id, "design_lock" if locked else "design_unlock", target.id)
    await session.commit()
    return view


async def reset_designs(session: AsyncSession, settings: Settings, admin: User) -> int:
    from app.services import user_service

    require(admin, settings, "design")
    changed = await user_service.reset_all_designs(session)
    report_repo.add_admin_log(session, admin.telegram_id, "design_reset_all", None, f"{changed} people")
    await session.commit()
    return changed


# ------------------------------------------------------- v10 chat control

CHAT_LOG_LIMIT = 500
NOTE_MAX = 500


def person_brief(user: User | None) -> dict | None:
    """Who is who in a chat, as admins see it (Telegram ID, @username, name)."""
    if user is None:
        return None
    return {
        "id": user.id,
        "telegram_id": user.telegram_id,
        "username": user.username,
        "name": telegram_info(user)["full_name"],
        "premium": user.has_premium(),
        "banned": user.is_banned_now(),
    }


async def user_chats(session: AsyncSession, settings: Settings, admin: User, target: User) -> list[dict]:
    """Every chat the person is in right now, with the other person's identity."""
    from app.database.repositories import chat_repo

    require(admin, settings, "chats")
    out = []
    for match in await chat_repo.get_active_matches(session, target.id):
        partner_id = match.partner_of(target.id)
        partner = await user_repo.get_by_id(session, partner_id) if partner_id is not None else None
        out.append({
            "match_id": match.id,
            "origin": match.origin,
            "started": match.started_at.isoformat(),
            "last_message": match.last_message_at.isoformat() if match.last_message_at else None,
            "messages": match.messages_count,
            "partner": person_brief(partner),
        })
    report_repo.add_admin_log(session, admin.telegram_id, "view_chats", target.id)
    await session.commit()
    return out


async def chat_members(session: AsyncSession, match_id: int) -> tuple[AnonymousMatch, User | None, User | None]:
    match = await session.get(AnonymousMatch, match_id)
    if match is None:
        raise ServiceError("not_found", 404)
    a = await user_repo.get_by_id(session, match.user_a_id) if match.user_a_id else None
    b = await user_repo.get_by_id(session, match.user_b_id) if match.user_b_id else None
    return match, a, b


async def chat_log(session: AsyncSession, settings: Settings, admin: User, match_id: int) -> dict:
    """The stored history of one chat (what the server still keeps: 1-5 days, no view-once photos)."""
    from app.database.models import ChatMessage
    from app.services import chat_history_service

    require(admin, settings, "chats")
    match, a, b = await chat_members(session, match_id)
    rows = (await session.execute(
        select(ChatMessage).where(ChatMessage.match_id == match_id)
        .order_by(ChatMessage.id.desc()).limit(CHAT_LOG_LIMIT)
    )).scalars().all()
    items = []
    for row in reversed(rows):
        item = chat_history_service.payload(row, row.sender_id or 0)
        item.pop("dir", None)
        item["sender_id"] = row.sender_id
        items.append(item)
    report_repo.add_admin_log(session, admin.telegram_id, "view_chat", a.id if a else None, f"match #{match_id}")
    await session.commit()
    return {
        "match_id": match.id,
        "status": match.status,
        "started": match.started_at.isoformat(),
        "messages": match.messages_count,
        "members": [person_brief(a), person_brief(b)],
        "items": items,
    }


ACTIVE_CHATS_PAGE = 50


async def active_chats(session: AsyncSession, settings: Settings, admin: User, query: str = "",
                       offset: int = 0) -> dict:
    """v17: every running chat (newest message first) - staff find any chat from the chat tab.
    `query`: an internal id, a Telegram ID, @username or a nickname of one of the two."""
    from app.database.models import MATCH_ACTIVE

    require(admin, settings, "chats")
    stmt = select(AnonymousMatch).where(AnonymousMatch.status == MATCH_ACTIVE)
    query = (query or "").strip().lstrip("@")
    if query:
        people = select(User.id).outerjoin(UserProfile, UserProfile.user_id == User.id).where(or_(
            User.username.ilike(f"%{query}%"), UserProfile.nickname.ilike(f"%{query}%"),
            *([User.id == int(query), User.telegram_id == int(query)] if query.isdigit() else []),
        ))
        stmt = stmt.where(or_(AnonymousMatch.user_a_id.in_(people), AnonymousMatch.user_b_id.in_(people),
                              *([AnonymousMatch.id == int(query)] if query.isdigit() else [])))
    total = int(await session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = (await session.execute(
        stmt.order_by(func.coalesce(AnonymousMatch.last_message_at, AnonymousMatch.started_at).desc())
        .offset(offset).limit(ACTIVE_CHATS_PAGE)
    )).scalars().all()
    ids = {uid for m in rows for uid in (m.user_a_id, m.user_b_id) if uid}
    users = {u.id: u for u in (await session.execute(select(User).where(User.id.in_(ids)))).scalars()} if ids else {}
    items = [{
        "match_id": m.id, "origin": m.origin, "messages": m.messages_count,
        "started": m.started_at.isoformat(),
        "last_message": m.last_message_at.isoformat() if m.last_message_at else None,
        "a": person_brief(users.get(m.user_a_id)), "b": person_brief(users.get(m.user_b_id)),
    } for m in rows]
    report_repo.add_admin_log(session, admin.telegram_id, "view_all_chats", None, query[:60] or None)
    await session.commit()
    nxt = offset + ACTIVE_CHATS_PAGE
    return {"items": items, "total": total, "next": nxt if nxt < total else None}


async def log_staff_chat(session: AsyncSession, settings: Settings, admin: User, target: User) -> None:
    require(admin, settings, "chats")
    if target.id == admin.id:
        raise ServiceError("self", 409)
    if not target.is_registered:
        raise ServiceError("not_found", 404)
    report_repo.add_admin_log(session, admin.telegram_id, "staff_chat", target.id)
    await session.commit()


# ------------------------------------------------------------ v17 maintenance

def _dir_size(path) -> tuple[int, int]:
    """(bytes, files) under a folder."""
    total = files = 0
    if path.exists():
        for item in path.rglob("*"):
            if item.is_file():
                files += 1
                try:
                    total += item.stat().st_size
                except OSError:
                    pass
    return total, files


async def storage_stats(session: AsyncSession, settings: Settings, admin: User) -> dict:
    """Disk use of photos / stories / chat media / voice / logs / the database."""
    from pathlib import Path

    from app.database.models import ChatMessage, GroupMessage, MSG_IMAGE, MSG_VOICE

    require(admin, settings, "cleanup")
    media = settings.media_path
    folders = {}
    for sub in sorted(p.name for p in media.iterdir() if p.is_dir()) if media.exists() else []:
        size, files = _dir_size(media / sub)
        folders[sub] = {"bytes": size, "files": files}
    log_bytes, log_files = _dir_size(settings.log_path)
    db_bytes = 0
    if settings.is_sqlite:
        raw = settings.database_url.split("///", 1)[-1]
        for suffix in ("", "-wal", "-shm"):
            path = Path(raw + suffix)
            if path.exists():
                db_bytes += path.stat().st_size

    async def count(model, kind):
        return int(await session.scalar(select(func.count(model.id)).where(model.kind == kind)) or 0)

    return {
        "folders": folders,
        "logs": {"bytes": log_bytes, "files": log_files},
        "database": {"bytes": db_bytes},
        "chat": {"images": await count(ChatMessage, MSG_IMAGE), "voice": await count(ChatMessage, MSG_VOICE),
                 "group_images": await count(GroupMessage, MSG_IMAGE), "group_voice": await count(GroupMessage, MSG_VOICE)},
    }


CLEAN_KINDS = ("orphans", "chat_images", "chat_voice", "stories", "logs")


async def clean_media(session: AsyncSession, settings: Settings, admin: User, kind: str, days: int) -> dict:
    """Free disk space. orphans: files nothing points to; chat_images / chat_voice: photos /
    voice messages older than `days` (the message stays, marked as removed); stories: expired
    story photos; logs: rotated log files. -> {"files", "bytes"}"""
    import os

    from sqlalchemy import update as sa_update

    from app.database.models import ChatMessage, GroupMessage, MSG_IMAGE, MSG_VOICE, Story, UserProfile as Prof
    from app.services import media_service

    require(admin, settings, "cleanup")
    if kind not in CLEAN_KINDS or not 0 <= days <= 3650:
        raise ServiceError("invalid")
    freed = files = 0

    def drop(path) -> None:
        nonlocal freed, files
        try:
            size = path.stat().st_size
            path.unlink()
            freed += size
            files += 1
        except OSError:
            pass

    cutoff = utcnow() - timedelta(days=days)
    media = settings.media_path
    if kind == "orphans":
        used: set[str] = set()
        for col in (ChatMessage.media, GroupMessage.media, Story.file, Prof.photo):
            used |= {n for n in (await session.execute(select(col).where(col.is_not(None)))).scalars() if n}
        for path in media.rglob("*") if media.exists() else []:
            # files younger than an hour may belong to a message being saved right now
            if path.is_file() and path.name not in used and utcnow().timestamp() - path.stat().st_mtime > 3600:
                drop(path)
    elif kind in ("chat_images", "chat_voice"):
        msg_kind = MSG_IMAGE if kind == "chat_images" else MSG_VOICE
        for model in (ChatMessage, GroupMessage):
            rows = (await session.execute(
                select(model.id, model.media).where(model.kind == msg_kind, model.media.is_not(None),
                                                    model.created_at < cutoff)
            )).all()
            for _, name in rows:
                path = media_service.media_file(settings, "chat", name)
                if path is not None:
                    drop(path)
            if rows:
                await session.execute(sa_update(model).where(model.id.in_([r[0] for r in rows]))
                                      .values(media=None, kind="text", text="🗑"))
    elif kind == "stories":
        rows = (await session.execute(select(Story).where(Story.expires_at < utcnow() - timedelta(days=days)))).scalars().all()
        for story in rows:
            path = media_service.media_file(settings, "stories", story.file)
            if path is not None:
                drop(path)
            await session.delete(story)
    elif kind == "logs":
        log_dir = settings.log_path
        for path in log_dir.glob("*") if log_dir.exists() else []:
            # the live log file stays; rotated ones (bot.log.1, ...) go
            if path.is_file() and not path.name.endswith(".log") and os.path.getmtime(path) < cutoff.timestamp():
                drop(path)
    report_repo.add_admin_log(session, admin.telegram_id, "cleanup", None, f"{kind} days={days} files={files} bytes={freed}")
    await session.commit()
    return {"files": files, "bytes": freed}


async def log_cache_clear(session: AsyncSession, settings: Settings, admin: User, detail: str) -> None:
    require(admin, settings, "cleanup")
    report_repo.add_admin_log(session, admin.telegram_id, "cache_clear", None, detail[:200])
    await session.commit()


async def user_groups(session: AsyncSession, settings: Settings, admin: User, target: User) -> list[dict]:
    """v10.5: the groups a person is in, with every member's identity."""
    from app.services import groupchat_service

    require(admin, settings, "chats")
    out = []
    for group in await groupchat_service.groups_of_user(session, target.id):
        ids = await groupchat_service.member_ids(session, group.id)
        members = [person_brief(await user_repo.get_by_id(session, uid)) for uid in ids]
        out.append({"id": group.id, "title": group.title, "emoji": group.emoji, "owner_id": group.owner_id,
                    "created": group.created_at.isoformat(), "members": [m for m in members if m]})
    return out


async def group_log(session: AsyncSession, settings: Settings, admin: User, group_id: int) -> dict:
    """v10.5: the stored messages of a group (what the server still keeps)."""
    from app.database.models import ChatGroup, GroupMessage
    from app.services import groupchat_service

    require(admin, settings, "chats")
    group = await session.get(ChatGroup, group_id)
    if group is None:
        raise ServiceError("not_found", 404)
    rows = (await session.execute(
        select(GroupMessage).where(GroupMessage.group_id == group_id).order_by(GroupMessage.id.desc()).limit(CHAT_LOG_LIMIT)
    )).scalars().all()
    ids = await groupchat_service.member_ids(session, group_id)
    members = [person_brief(await user_repo.get_by_id(session, uid)) for uid in ids]
    report_repo.add_admin_log(session, admin.telegram_id, "view_group", None, f"group #{group_id}")
    await session.commit()
    return {
        "id": group.id, "title": group.title, "emoji": group.emoji, "owner_id": group.owner_id,
        "created": group.created_at.isoformat(), "members": [m for m in members if m],
        "items": [groupchat_service.message_payload(r, 0) for r in reversed(rows)],
    }


async def close_group(session: AsyncSession, settings: Settings, admin: User, group_id: int) -> list[int]:
    from app.database.models import ChatGroup
    from app.services import groupchat_service

    require(admin, settings, "chats")
    group = await session.get(ChatGroup, group_id)
    if group is None:
        raise ServiceError("not_found", 404)
    ids = await groupchat_service.member_ids(session, group_id)
    report_repo.add_admin_log(session, admin.telegram_id, "group_close", None, f"group #{group_id}: {group.title}")
    await session.commit()
    await groupchat_service.delete_group(session, settings, group)
    return ids


async def log_chat_action(
    session: AsyncSession, settings: Settings, admin: User, match_id: int, action: str, text: str = ""
) -> str:
    """Check rights for a chat action (note / end / watch) and write it to admin_logs."""
    require(admin, settings, "chats")
    text = clean_text(text, NOTE_MAX) if text else ""
    if action == "chat_note" and not text:
        raise ServiceError("empty")
    if len(text) > NOTE_MAX:
        raise ServiceError("too_long")
    report_repo.add_admin_log(session, admin.telegram_id, action, None, f"match #{match_id}" + (f": {text[:160]}" if text else ""))
    await session.commit()
    return text


MAX_PINNED_PER_KIND = 3


async def pin_post(session: AsyncSession, settings: Settings, admin: User, post_id: int, pinned: bool) -> Post:
    require(admin, settings, "moderate")
    post = await session.get(Post, post_id)
    if post is None:
        raise ServiceError("not_found", 404)
    if pinned:
        if post.status != "approved":
            raise ServiceError("invalid")
        if post.pinned_at is None:
            count = await session.scalar(
                select(func.count(Post.id)).where(Post.kind == post.kind, Post.pinned_at.is_not(None))
            )
            if (count or 0) >= MAX_PINNED_PER_KIND:
                raise ServiceError("pin_limit", 409)
            post.pinned_at = utcnow()
    else:
        post.pinned_at = None
    report_repo.add_admin_log(session, admin.telegram_id, "post_pin" if pinned else "post_unpin", post.author_id, f"post #{post.id}")
    await session.commit()
    return post


# ------------------------------------------------------------ announcement

ANNOUNCEMENT_KEY = "announcement"
ANNOUNCEMENT_MAX = 300


async def get_announcement_config(session: AsyncSession) -> dict:
    row = await session.get(AppConfig, ANNOUNCEMENT_KEY)
    data = {"active": False, "texts": {lang: "" for lang in SUPPORTED_LANGUAGES}, "version": 0}
    if row is not None:
        try:
            stored = json.loads(row.value)
            data.update({k: stored[k] for k in ("active", "texts", "version") if k in stored})
        except (ValueError, TypeError):
            logger.warning("app_config announcement is not valid JSON; ignoring it")
    return data


async def set_announcement(session: AsyncSession, settings: Settings, admin: User, active: bool, texts: dict) -> dict:
    require(admin, settings, "announce")
    clean = {lang: clean_text(str(texts.get(lang, "")), ANNOUNCEMENT_MAX) for lang in SUPPORTED_LANGUAGES}
    if any(len(v) > ANNOUNCEMENT_MAX for v in clean.values()):
        raise ServiceError("too_long")
    if active and not any(clean.values()):
        raise ServiceError("empty")
    current = await get_announcement_config(session)
    changed = current["texts"] != clean
    # A new version re-shows the banner to people who closed the previous one.
    data = {"active": bool(active), "texts": clean, "version": current["version"] + (1 if changed else 0)}
    row = await session.get(AppConfig, ANNOUNCEMENT_KEY)
    if row is None:
        session.add(AppConfig(key=ANNOUNCEMENT_KEY, value=json.dumps(data, ensure_ascii=False)))
    else:
        row.value = json.dumps(data, ensure_ascii=False)
    report_repo.add_admin_log(session, admin.telegram_id, "announcement", None, "on" if active else "off")
    await session.commit()
    return data


async def public_announcement(session: AsyncSession, lang: str) -> dict | None:
    """The active banner in the viewer's language (falls back to any filled language)."""
    data = await get_announcement_config(session)
    if not data["active"]:
        return None
    texts = data["texts"]
    text = texts.get(lang) or next((v for v in texts.values() if v), "")
    return {"version": data["version"], "text": text} if text else None