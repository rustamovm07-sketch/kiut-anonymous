"""v23 bonus quests: tasks with rewards (points / Premium days / a gift), checked by the bot
(Telegram channel), by an admin (screenshot) or not at all (open a link).

- Each student gets each reward once (one claim row per quest and student).
- A rejected screenshot can be sent again; a pending one waits for an admin.
- Rewards are given in the same transaction that approves the claim (no double payment).
- The daily reminder goes only to people who still have quests to do and did not mute it.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.text import TASHKENT_TZ, clean_text
from app.database.base import utcnow
from app.database.models import (
    CLAIM_APPROVED,
    CLAIM_PENDING,
    CLAIM_REJECTED,
    QUEST_KINDS,
    QUEST_VERIFY,
    SOURCE_QUEST,
    AppConfig,
    Gift,
    Quest,
    QuestClaim,
    QuestReminder,
    User,
)
from app.database.repositories import report_repo
from app.services import admin_service
from app.services.errors import ServiceError

logger = logging.getLogger(__name__)

TITLE_MAX, DESCRIPTION_MAX, URL_MAX, NOTE_MAX = 120, 1000, 300, 300
POINTS_MAX = 100_000
PREMIUM_DAYS_MAX = 365
MAX_ACTIVE = 30
PROOF_SIDE = 1600
PAGE = 20
REMIND_KEY, REMIND_HOUR_KEY = "quest_remind", "quest_remind_hour"
REMIND_HOURS = (9, 12, 15, 18, 20)
DEFAULT_REMIND_HOUR = 18
_CHAT_RE = re.compile(r"^(@[A-Za-z][A-Za-z0-9_]{3,31}|-100\d{6,15})$")
_TME_RE = re.compile(r"^(?:https?://)?(?:t\.me|telegram\.me)/([A-Za-z][A-Za-z0-9_]{3,31})/?$")


# ------------------------------------------------------------------ helpers

def _text(value: object, limit: int) -> str:
    return " ".join(clean_text(value or "", limit).split())[:limit]


def _int(value: object, low: int, high: int) -> int:
    if isinstance(value, bool):
        raise ServiceError("quest_bad_reward", 400)
    try:
        number = int(value or 0)
    except (TypeError, ValueError):
        raise ServiceError("quest_bad_reward", 400) from None
    if not low <= number <= high:
        raise ServiceError("quest_bad_reward", 400)
    return number


def _url(value: object) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    if len(text) > URL_MAX or not text.startswith("https://") or any(c.isspace() for c in text):
        raise ServiceError("quest_bad_url", 400)
    return text


def chat_of(value: object, url: str = "") -> str:
    """@channel / -100id / a t.me link -> the chat id the bot asks about ("" if none)."""
    text = str(value or "").strip()
    if not text and url:
        text = url
    match = _TME_RE.match(text)
    if match:
        text = "@" + match.group(1)
    if text and not text.startswith(("@", "-")):
        text = "@" + text
    if text and not _CHAT_RE.match(text):
        raise ServiceError("quest_bad_chat", 400)
    return text


def _gift(value: object) -> str:
    from app.services.luxe_service import GIFTS

    code = str(value or "")
    if code and code not in GIFTS:
        raise ServiceError("quest_bad_reward", 400)
    return code


def _is_live(q: Quest, now: datetime | None = None) -> bool:
    return bool(q.active) and (q.ends_at is None or q.ends_at > (now or utcnow()))


def rewards_of(q: Quest) -> dict:
    return {"points": q.reward_points, "premium_days": q.reward_premium_days, "gift": q.reward_gift or None}


def card(q: Quest, claim: QuestClaim | None = None) -> dict:
    link = q.url or (f"https://t.me/{q.chat[1:]}" if q.chat.startswith("@") else "")
    return {
        "id": q.id, "kind": q.kind, "verify": q.verify, "title": q.title, "description": q.description,
        "url": link, "rewards": rewards_of(q), "ends_at": q.ends_at.isoformat() if q.ends_at else None,
        "status": claim.status if claim is not None else None,
        "note": claim.note if claim is not None and claim.status == CLAIM_REJECTED else "",
    }


async def _live_quests(session: AsyncSession) -> list[Quest]:
    now = utcnow()
    rows = (await session.execute(
        select(Quest).where(Quest.active.is_(True)).order_by(Quest.sort, Quest.id)
    )).scalars()
    return [q for q in rows if _is_live(q, now)]


async def _claims_of(session: AsyncSession, user_id: int) -> dict[int, QuestClaim]:
    rows = (await session.execute(select(QuestClaim).where(QuestClaim.user_id == user_id))).scalars()
    return {c.quest_id: c for c in rows}


def _open(claim: QuestClaim | None) -> bool:
    """Still to do: never tried, or the screenshot was rejected."""
    return claim is None or claim.status == CLAIM_REJECTED


# ------------------------------------------------------------------ students

async def for_user(session: AsyncSession, user: User) -> dict:
    quests = await _live_quests(session)
    claims = await _claims_of(session, user.id)
    items = [card(q, claims.get(q.id)) for q in quests]
    todo = [q for q in quests if _open(claims.get(q.id))]
    reminder = await session.get(QuestReminder, user.id)
    return {
        "items": items,
        "todo": len(todo),
        "todo_points": sum(q.reward_points for q in todo),
        "todo_premium_days": sum(q.reward_premium_days for q in todo),
        "done": sum(1 for c in claims.values() if c.status == CLAIM_APPROVED),
        "reminders": not (reminder is not None and reminder.muted),
    }


async def _live_quest(session: AsyncSession, quest_id: int) -> Quest:
    q = await session.get(Quest, quest_id)
    if q is None or not _is_live(q):
        raise ServiceError("not_found", 404)
    return q


async def telegram_member(bot, chat: str, telegram_id: int) -> bool | None:
    """Is the person a member of the channel / group? None = the bot cannot tell (not an admin there,
    wrong channel, Telegram down)."""
    if bot is None or not chat:
        return None
    try:
        member = await bot.get_chat_member(chat_id=chat, user_id=telegram_id)
    except Exception as exc:  # TelegramBadRequest / Forbidden / network
        logger.warning("quest check in %s failed: %s", chat, exc)
        return None
    status = getattr(member, "status", "")
    status = getattr(status, "value", status)
    if status in ("creator", "administrator", "member"):
        return True
    if status == "restricted":
        return bool(getattr(member, "is_member", False))
    return False


async def bot_is_admin(bot, chat: str) -> bool | None:
    """Can the bot check members of this channel? (it must be an admin there)"""
    if bot is None or not chat:
        return None
    try:
        me = await bot.get_me()
        member = await bot.get_chat_member(chat_id=chat, user_id=me.id)
    except Exception:
        return False
    status = getattr(member, "status", "")
    return getattr(status, "value", status) in ("administrator", "creator")


async def _reward(session: AsyncSession, user: User, q: Quest) -> None:
    from app.services import billing_service

    if q.reward_points:
        await session.execute(update(User).where(User.id == user.id).values(points=User.points + q.reward_points))
    if q.reward_premium_days:
        await billing_service.extend_premium(session, user, q.reward_premium_days, SOURCE_QUEST)
    if q.reward_gift:
        session.add(Gift(from_id=None, to_id=user.id, gift=q.reward_gift, anonymous=True))


async def claim(session: AsyncSession, settings: Settings, user: User, quest_id: int, image: str | None = None,
                bot=None) -> dict:
    """Do a quest: "auto" asks Telegram, "proof" stores the screenshot for an admin, "click" pays at once."""
    from app.services import media_service

    q = await _live_quest(session, quest_id)
    row = (await session.execute(select(QuestClaim).where(
        QuestClaim.quest_id == q.id, QuestClaim.user_id == user.id))).scalar_one_or_none()
    if row is not None and row.status == CLAIM_APPROVED:
        raise ServiceError("quest_done", 409)
    if row is not None and row.status == CLAIM_PENDING:
        raise ServiceError("quest_pending", 409)

    if q.verify == "auto":
        member = await telegram_member(bot, q.chat, user.telegram_id)
        if member is None:
            raise ServiceError("quest_check_failed", 503)
        if not member:
            raise ServiceError("quest_not_member", 409)
        status, proof = CLAIM_APPROVED, None
    elif q.verify == "proof":
        if not image:
            raise ServiceError("quest_need_proof", 400)
        proof = media_service.save_file(settings, "proofs", media_service.process_image(image, PROOF_SIDE))
        status = CLAIM_PENDING
    else:
        status, proof = CLAIM_APPROVED, None

    old_proof = row.proof if row is not None else None
    if row is None:
        row = QuestClaim(quest_id=q.id, user_id=user.id)
        session.add(row)
    row.status, row.proof, row.note, row.created_at = status, proof, "", utcnow()
    row.reviewed_at = utcnow() if status == CLAIM_APPROVED else None
    row.reviewed_by = None
    if status == CLAIM_APPROVED:
        await _reward(session, user, q)
    await session.commit()
    media_service.delete_file(settings, "proofs", old_proof)
    await session.refresh(user, attribute_names=["points"])
    return {"status": status, "rewards": rewards_of(q) if status == CLAIM_APPROVED else None, "points": user.points}


async def set_reminders(session: AsyncSession, user: User, on: bool) -> bool:
    row = await session.get(QuestReminder, user.id)
    if row is None:
        row = QuestReminder(user_id=user.id, muted=False)
        session.add(row)
    row.muted = not on
    await session.commit()
    return on


# ------------------------------------------------------------------ admin: quests

def _fields(data: dict) -> dict:
    kind = data.get("kind")
    if kind not in QUEST_KINDS:
        raise ServiceError("invalid", 400)
    title = _text(data.get("title"), TITLE_MAX)
    if len(title) < 3:
        raise ServiceError("quest_title", 400)
    url = _url(data.get("url"))
    verify = data.get("verify")
    if verify not in QUEST_VERIFY:
        verify = "auto" if kind == "telegram" else "proof"
    chat = chat_of(data.get("chat"), url) if kind == "telegram" else ""
    if verify == "auto" and (kind != "telegram" or not chat):
        raise ServiceError("quest_bad_chat", 400)
    fields = {
        "kind": kind, "verify": verify, "title": title,
        "description": clean_text(data.get("description") or "", DESCRIPTION_MAX)[:DESCRIPTION_MAX].strip(),
        "url": url, "chat": chat,
        "reward_points": _int(data.get("reward_points"), 0, POINTS_MAX),
        "reward_premium_days": _int(data.get("reward_premium_days"), 0, PREMIUM_DAYS_MAX),
        "reward_gift": _gift(data.get("reward_gift")),
        "active": bool(data.get("active", True)),
        "sort": _int(data.get("sort"), 0, 1000) if data.get("sort") not in (None, "") else 0,
    }
    if not (fields["reward_points"] or fields["reward_premium_days"] or fields["reward_gift"]):
        raise ServiceError("quest_no_reward", 400)
    ends = data.get("ends_at")
    fields["ends_at"] = None
    if ends:
        try:
            moment = datetime.fromisoformat(str(ends).replace("Z", "+00:00"))
        except ValueError:
            raise ServiceError("quest_bad_date", 400) from None
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=TASHKENT_TZ)
        fields["ends_at"] = moment
    return fields


async def _stats(session: AsyncSession) -> dict[int, dict[str, int]]:
    rows = (await session.execute(
        select(QuestClaim.quest_id, QuestClaim.status, func.count(QuestClaim.id)).group_by(QuestClaim.quest_id, QuestClaim.status)
    )).all()
    out: dict[int, dict[str, int]] = {}
    for qid, status, n in rows:
        out.setdefault(qid, {})[status] = int(n)
    return out


def admin_card(q: Quest, counts: dict[str, int] | None = None) -> dict:
    data = card(q)
    counts = counts or {}
    data.update({"chat": q.chat, "raw_url": q.url, "active": bool(q.active), "live": _is_live(q), "sort": q.sort,
                 "approved": counts.get(CLAIM_APPROVED, 0), "pending": counts.get(CLAIM_PENDING, 0),
                 "rejected": counts.get(CLAIM_REJECTED, 0)})
    return data


async def admin_list(session: AsyncSession, settings: Settings, admin: User) -> dict:
    admin_service.require(admin, settings, "quests")
    stats = await _stats(session)
    rows = (await session.execute(select(Quest).order_by(Quest.active.desc(), Quest.sort, Quest.id.desc()))).scalars()
    return {"items": [admin_card(q, stats.get(q.id)) for q in rows], "reminder": await reminder_config(session),
            "pending": await pending_count(session)}


async def save_quest(session: AsyncSession, settings: Settings, admin: User, data: dict, quest_id: int | None = None) -> Quest:
    admin_service.require(admin, settings, "quests")
    fields = _fields(data)
    if quest_id is None:
        live = await session.scalar(select(func.count(Quest.id)).where(Quest.active.is_(True)))
        if fields["active"] and int(live or 0) >= MAX_ACTIVE:
            raise ServiceError("quest_limit", 429)
        q = Quest(created_by=admin.telegram_id, **fields)
        session.add(q)
        await session.flush()
        action = "quest_create"
    else:
        q = await session.get(Quest, quest_id)
        if q is None:
            raise ServiceError("not_found", 404)
        for key, value in fields.items():
            setattr(q, key, value)
        action = "quest_edit"
    report_repo.add_admin_log(session, admin.telegram_id, action, None,
                              f"#{q.id} {q.title[:60]} · {q.reward_points}p/{q.reward_premium_days}d/{q.reward_gift or '-'}")
    await session.commit()
    return q


async def delete_quest(session: AsyncSession, settings: Settings, admin: User, quest_id: int) -> None:
    """Removes the quest and its claims (screenshots waiting for review are deleted too)."""
    from app.services import media_service

    admin_service.require(admin, settings, "quests")
    q = await session.get(Quest, quest_id)
    if q is None:
        raise ServiceError("not_found", 404)
    proofs = list((await session.execute(select(QuestClaim.proof).where(
        QuestClaim.quest_id == q.id, QuestClaim.proof.is_not(None)))).scalars())
    await session.execute(QuestClaim.__table__.delete().where(QuestClaim.quest_id == q.id))
    await session.delete(q)
    report_repo.add_admin_log(session, admin.telegram_id, "quest_delete", None, f"#{q.id} {q.title[:60]}")
    await session.commit()
    for name in proofs:
        media_service.delete_file(settings, "proofs", name)


# ------------------------------------------------------------------ admin: screenshots

async def pending_count(session: AsyncSession) -> int:
    return int(await session.scalar(select(func.count(QuestClaim.id)).where(QuestClaim.status == CLAIM_PENDING)) or 0)


async def pending(session: AsyncSession, settings: Settings, admin: User, offset: int = 0) -> dict:
    from app.services import profile_service

    admin_service.require(admin, settings, "quests")
    rows = (await session.execute(
        select(QuestClaim, Quest, User).join(Quest, Quest.id == QuestClaim.quest_id).join(User, User.id == QuestClaim.user_id)
        .where(QuestClaim.status == CLAIM_PENDING).order_by(QuestClaim.created_at, QuestClaim.id)
        .offset(max(0, offset)).limit(PAGE + 1)
    )).all()
    items = []
    for c, q, u in rows[:PAGE]:
        prof = await profile_service.get_profile(session, u.id)
        items.append({
            "id": c.id, "created": c.created_at.isoformat(),
            "proof": f"/media/proofs/{c.proof}" if c.proof else None,
            "quest": {"id": q.id, "title": q.title, "kind": q.kind, "url": card(q)["url"], "rewards": rewards_of(q)},
            "user": {"id": u.id, "telegram_id": u.telegram_id, "username": u.username,
                     "name": " ".join(p for p in (u.tg_first_name, u.tg_last_name) if p),
                     "nickname": prof.nickname if prof is not None else None},
        })
    return {"items": items, "next": offset + PAGE if len(rows) > PAGE else None, "total": await pending_count(session)}


async def review(session: AsyncSession, settings: Settings, admin: User, claim_id: int, approve: bool,
                 note: str = "") -> tuple[QuestClaim, Quest]:
    """Approve (the reward is paid in the same transaction) or reject (with a reason) a screenshot."""
    from app.services import media_service

    admin_service.require(admin, settings, "quests")
    row = await session.get(QuestClaim, claim_id)
    if row is None or row.status != CLAIM_PENDING:
        raise ServiceError("quest_reviewed", 409)
    q = await session.get(Quest, row.quest_id)
    user = await session.get(User, row.user_id)
    if q is None or user is None:
        raise ServiceError("not_found", 404)
    proof = row.proof
    row.status = CLAIM_APPROVED if approve else CLAIM_REJECTED
    row.note = "" if approve else _text(note, NOTE_MAX)
    row.reviewed_at, row.reviewed_by, row.proof = utcnow(), admin.telegram_id, None
    if approve:
        await _reward(session, user, q)
    report_repo.add_admin_log(session, admin.telegram_id, "quest_approve" if approve else "quest_reject", user.id,
                              f"#{q.id} {q.title[:60]}")
    await session.commit()
    media_service.delete_file(settings, "proofs", proof)  # the screenshot is not kept after the review
    return row, q


# ------------------------------------------------------------------ daily reminder

async def _config(session: AsyncSession, key: str) -> str | None:
    row = await session.get(AppConfig, key)
    return row.value if row is not None else None


async def _set_config(session: AsyncSession, key: str, value: str) -> None:
    row = await session.get(AppConfig, key)
    if row is None:
        session.add(AppConfig(key=key, value=value))
    else:
        row.value = value


async def reminder_config(session: AsyncSession) -> dict:
    hour = await _config(session, REMIND_HOUR_KEY)
    return {"on": (await _config(session, REMIND_KEY)) != "off",
            "hour": int(hour) if hour and hour.isdigit() and int(hour) in REMIND_HOURS else DEFAULT_REMIND_HOUR,
            "hours": list(REMIND_HOURS)}


async def set_reminder_config(session: AsyncSession, settings: Settings, admin: User, data: dict) -> dict:
    admin_service.require(admin, settings, "quests")
    if "on" in data:
        await _set_config(session, REMIND_KEY, "on" if data.get("on") else "off")
    if "hour" in data:
        if data.get("hour") not in REMIND_HOURS or isinstance(data.get("hour"), bool):
            raise ServiceError("invalid", 400)
        await _set_config(session, REMIND_HOUR_KEY, str(data["hour"]))
    report_repo.add_admin_log(session, admin.telegram_id, "quest_reminder", None, str(data)[:100])
    await session.commit()
    return await reminder_config(session)


async def due_reminders(session: AsyncSession, now: datetime | None = None) -> list[tuple[int, int, int, int]]:
    """Once a day after the set hour: (user id, quests to do, their points, their Premium days).

    Only registered, not banned people who did not block the bot, still have something to do and
    did not press "do not remind". Marked before sending (a crash never sends twice)."""
    cfg = await reminder_config(session)
    local = (now or utcnow()).astimezone(TASHKENT_TZ)
    if not cfg["on"] or local.hour < cfg["hour"]:
        return []
    quests = await _live_quests(session)
    if not quests:
        return []
    today = local.date().isoformat()
    users = list((await session.execute(
        select(User).where(User.terms_accepted_at.is_not(None), User.bot_blocked.is_(False))
    )).scalars())
    reminders = {r.user_id: r for r in (await session.execute(select(QuestReminder))).scalars()}
    claims: dict[int, dict[int, QuestClaim]] = {}
    for c in (await session.execute(select(QuestClaim))).scalars():
        claims.setdefault(c.user_id, {})[c.quest_id] = c
    out = []
    for u in users:
        if u.is_banned_now():
            continue
        r = reminders.get(u.id)
        if r is not None and (r.muted or r.last_day == today):
            continue
        mine = claims.get(u.id, {})
        todo = [q for q in quests if _open(mine.get(q.id))]
        if not todo:
            continue
        if r is None:
            r = QuestReminder(user_id=u.id, muted=False)
            session.add(r)
        r.last_day = today
        out.append((u.id, len(todo), sum(q.reward_points for q in todo), sum(q.reward_premium_days for q in todo)))
    await session.commit()
    return out
