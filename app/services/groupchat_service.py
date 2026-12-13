"""v10.5 group chats: 2-4 friends together (see app.database.models.groups).

* Only Premium people create groups (up to `premium_groups`), from their mutual friends;
  the friends they add may be on the free plan.
* The creator ("owner") adds / removes people, renames and deletes the group, and may
  delete any message. Everyone may leave; when the owner leaves, the longest member
  takes over; the last one to leave deletes the group.
* Messages travel through the chat hub (same checks as pair chats); this module stores
  them, gives the history in the reader's window (24 h, Premium 5 days) and cleans up.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import plans
from app.core.config import Settings
from app.core.text import clean_text, contains_link
from app.database.base import utcnow
from app.database.models import (
    GROUP_MSG_SYSTEM,
    MSG_IMAGE,
    MSG_VOICE,
    ChatGroup,
    ChatGroupMember,
    GroupMessage,
    User,
    UserProfile,
)
from app.database.repositories import chat_repo, user_repo
from app.services import chat_history_service, media_service, profile_service
from app.services.errors import ServiceError

TITLE_MAX = 40
EMOJIS = ("👥", "🔥", "🎮", "📚", "🎧", "⚽", "💜", "🍕", "🌙", "🚀", "🎓", "😂")
PAGE = 300
UNSEND_WINDOW = 3600  # seconds a sender can take a message back (the owner: any time)


# ----------------------------------------------------------------- helpers

def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def ms(value: datetime | None) -> int | None:
    return int(_aware(value).timestamp() * 1000) if value else None


def name_of(profile: UserProfile | None, user: User | None) -> str:
    """The name group members see (the chat nickname; never the Telegram name)."""
    if user is None:
        return "🎭"
    if profile is not None and profile.incognito and plans.at_least(user, "premium"):
        return "🕶"
    return profile.nickname if profile is not None and profile.nickname else "🎭"


def max_groups(settings: Settings, user: User) -> int:
    return plans.of(settings, user).groups  # v17: by tier (Premium and up)


def group_size(settings: Settings, owner: User | None) -> int:
    """People in one group: the owner's tier decides (VIP: bigger groups)."""
    return plans.of(settings, owner).group_size if owner is not None else settings.group_max_members


async def member_ids(session: AsyncSession, group_id: int) -> list[int]:
    rows = await session.execute(
        select(ChatGroupMember.user_id).where(ChatGroupMember.group_id == group_id).order_by(ChatGroupMember.id)
    )
    return list(rows.scalars())


async def membership(session: AsyncSession, group_id: int, user_id: int) -> tuple[ChatGroup, ChatGroupMember]:
    group = await session.get(ChatGroup, group_id)
    member = await session.scalar(
        select(ChatGroupMember).where(ChatGroupMember.group_id == group_id, ChatGroupMember.user_id == user_id)
    )
    if group is None or member is None:
        raise ServiceError("not_found", 404)
    if group.owner_id is None:  # the owner deleted their account: the longest member takes over
        group.owner_id = (await member_ids(session, group_id))[0]
        await session.commit()
    return group, member


async def _owned_count(session: AsyncSession, user_id: int) -> int:
    return int(await session.scalar(select(func.count(ChatGroup.id)).where(ChatGroup.owner_id == user_id)) or 0)


def _clean_title(raw: object) -> str:
    title = clean_text(raw, TITLE_MAX).replace("\n", " ").strip()
    if not title:
        raise ServiceError("empty")
    if contains_link(title) or "@" in title:
        raise ServiceError("links_blocked")
    return title


async def _check_friends(session: AsyncSession, owner: User, ids: list[int]) -> list[int]:
    """The people the owner may put in a group: mutual friends, registered, not banned, not blocked."""
    clean: list[int] = []
    for uid in ids:
        if not isinstance(uid, int) or isinstance(uid, bool) or uid == owner.id or uid in clean:
            continue
        other = await user_repo.get_by_id(session, uid)
        if other is None or not other.is_registered or other.is_banned_now():
            raise ServiceError("not_found", 404)
        if not await profile_service.is_friend(session, owner.id, uid):
            raise ServiceError("not_friends")
        if await chat_repo.is_blocked_between(session, owner.id, uid):
            raise ServiceError("not_found", 404)
        clean.append(uid)
    return clean


async def _system(session: AsyncSession, group_id: int, message_id: int, event: str, name: str = "",
                  by: str = "") -> GroupMessage:
    row = GroupMessage(id=message_id, group_id=group_id, sender_id=None, kind=GROUP_MSG_SYSTEM,
                       text=json.dumps({"e": event, "name": name, "by": by}, ensure_ascii=False))
    session.add(row)
    return row


async def names_for(session: AsyncSession, ids: list[int]) -> dict[int, str]:
    if not ids:
        return {}
    profiles = await profile_service.profiles_for(session, ids)
    users = {u.id: u for u in (await session.execute(select(User).where(User.id.in_(ids)))).scalars()}
    return {uid: name_of(profiles.get(uid), users.get(uid)) for uid in ids}


# ----------------------------------------------------------------- views

def message_payload(row: GroupMessage, viewer_id: int) -> dict:
    out: dict = {
        "id": row.id, "ts": ms(row.created_at), "kind": row.kind, "text": row.text or "",
        "sender_id": row.sender_id, "dir": "out" if row.sender_id == viewer_id else "in",
    }
    if row.kind == GROUP_MSG_SYSTEM:
        out["dir"] = "system"
        try:
            out["event"] = json.loads(row.text or "{}")
        except ValueError:
            out["event"] = {}
        out["text"] = ""
    elif row.kind == MSG_IMAGE:
        out["image"] = chat_history_service.media_url(row.media)
    elif row.kind == MSG_VOICE:
        out["audio"] = chat_history_service.media_url(row.media)
        out["duration"] = row.duration or 0
    if row.reply:
        try:
            reply = json.loads(row.reply)
            out["reply"] = {"id": reply.get("id"), "text": reply.get("text", ""), "sender_id": reply.get("sender_id")}
        except (ValueError, AttributeError):
            pass
    return out


async def group_view(session: AsyncSession, settings: Settings, group: ChatGroup, viewer: User,
                     member: ChatGroupMember | None = None, ids: list[int] | None = None) -> dict:
    ids = ids if ids is not None else await member_ids(session, group.id)
    since = chat_history_service.since_for(settings, viewer)
    last = await session.scalar(
        select(GroupMessage).where(GroupMessage.group_id == group.id, GroupMessage.created_at >= since)
        .order_by(GroupMessage.id.desc()).limit(1)
    )
    read_id = member.last_read_id if member is not None else 0
    unread = int(await session.scalar(
        select(func.count(GroupMessage.id)).where(
            GroupMessage.group_id == group.id, GroupMessage.id > read_id, GroupMessage.created_at >= since,
            GroupMessage.sender_id.is_not(None), GroupMessage.sender_id != viewer.id,
        )
    ) or 0)
    return {
        "id": group.id, "title": group.title, "emoji": group.emoji, "owner_id": group.owner_id,
        "is_owner": group.owner_id == viewer.id, "members": ids, "size": len(ids),
        "max_members": group_size(settings, await session.get(User, group.owner_id) if group.owner_id else None),
        "unread": unread, "read_id": read_id,
        "last": message_payload(last, viewer.id) if last is not None else None,
        "last_ts": ms(group.last_message_at) or ms(group.created_at),
    }


async def my_groups(session: AsyncSession, settings: Settings, user: User) -> list[dict]:
    rows = (await session.execute(
        select(ChatGroup, ChatGroupMember).join(ChatGroupMember, ChatGroupMember.group_id == ChatGroup.id)
        .where(ChatGroupMember.user_id == user.id)
    )).all()
    out = [await group_view(session, settings, g, user, m) for g, m in rows]
    out.sort(key=lambda g: g["last_ts"] or 0, reverse=True)
    return out


# ----------------------------------------------------------------- changes

async def create(session: AsyncSession, settings: Settings, user: User, title: object, emoji: object,
                 friend_ids: list, message_id: int) -> ChatGroup:
    if max_groups(settings, user) <= 0:
        raise ServiceError("premium_required", 402)
    if await _owned_count(session, user.id) >= max_groups(settings, user):
        raise ServiceError("groups_limit", 409)
    clean_title = _clean_title(title)
    ids = await _check_friends(session, user, friend_ids if isinstance(friend_ids, list) else [])
    if not ids:
        raise ServiceError("group_empty")
    if len(ids) + 1 > group_size(settings, user):
        raise ServiceError("group_full", 409)
    group = ChatGroup(title=clean_title, emoji=emoji if emoji in EMOJIS else EMOJIS[0], owner_id=user.id)
    session.add(group)
    await session.flush()
    for uid in [user.id, *ids]:
        session.add(ChatGroupMember(group_id=group.id, user_id=uid))
    names = await names_for(session, [user.id])
    await _system(session, group.id, message_id, "created", names.get(user.id, ""))
    group.last_message_at = utcnow()
    await session.commit()
    return group


async def add_members(session: AsyncSession, settings: Settings, user: User, group_id: int, friend_ids: list,
                      new_id: Callable[[], int]) -> list[int]:
    group, _ = await membership(session, group_id, user.id)
    if group.owner_id != user.id:
        raise ServiceError("forbidden", 403)
    current = await member_ids(session, group_id)
    ids = [uid for uid in await _check_friends(session, user, friend_ids if isinstance(friend_ids, list) else [])
           if uid not in current]
    if not ids:
        raise ServiceError("group_empty")
    if len(current) + len(ids) > group_size(settings, user):
        raise ServiceError("group_full", 409)
    names = await names_for(session, ids + [user.id])
    for uid in ids:
        session.add(ChatGroupMember(group_id=group_id, user_id=uid))
        await _system(session, group_id, new_id(), "added", names.get(uid, ""), names.get(user.id, ""))
    group.last_message_at = utcnow()
    await session.commit()
    return ids


async def remove_member(session: AsyncSession, settings: Settings, user: User, group_id: int, target_id: int,
                        message_id: int) -> dict:
    """The owner removes someone, or a person leaves (target == user).
    -> {"left": id, "owner_id": new owner or None, "deleted": bool}"""
    group, _ = await membership(session, group_id, user.id)
    if target_id != user.id and group.owner_id != user.id:
        raise ServiceError("forbidden", 403)
    target = await session.scalar(
        select(ChatGroupMember).where(ChatGroupMember.group_id == group_id, ChatGroupMember.user_id == target_id)
    )
    if target is None:
        raise ServiceError("not_found", 404)
    names = await names_for(session, [target_id, user.id])
    await session.delete(target)
    await session.flush()
    rest = await member_ids(session, group_id)
    if not rest:
        await delete_group(session, settings, group)
        return {"left": target_id, "owner_id": None, "deleted": True}
    if group.owner_id == target_id or group.owner_id not in rest:
        group.owner_id = rest[0]  # the longest member takes over
    event = "left" if target_id == user.id else "removed"
    await _system(session, group_id, message_id, event, names.get(target_id, ""),
                  names.get(user.id, "") if event == "removed" else "")
    group.last_message_at = utcnow()
    await session.commit()
    return {"left": target_id, "owner_id": group.owner_id, "deleted": False}


async def rename(session: AsyncSession, user: User, group_id: int, title: object, emoji: object,
                 message_id: int) -> ChatGroup:
    group, _ = await membership(session, group_id, user.id)
    if group.owner_id != user.id:
        raise ServiceError("forbidden", 403)
    group.title = _clean_title(title)
    if emoji in EMOJIS:
        group.emoji = emoji
    names = await names_for(session, [user.id])
    await _system(session, group_id, message_id, "renamed", group.title, names.get(user.id, ""))
    group.last_message_at = utcnow()
    await session.commit()
    return group


async def delete_group(session: AsyncSession, settings: Settings, group: ChatGroup) -> None:
    """The group and every message / file of it."""
    names = [n for n in (await session.execute(
        select(GroupMessage.media).where(GroupMessage.group_id == group.id, GroupMessage.media.is_not(None))
    )).scalars() if n]
    await session.execute(delete(GroupMessage).where(GroupMessage.group_id == group.id))
    await session.execute(delete(ChatGroupMember).where(ChatGroupMember.group_id == group.id))
    await session.delete(group)
    await session.commit()
    for name in names:
        media_service.delete_file(settings, "chat", name)


async def close_by_owner(session: AsyncSession, settings: Settings, user: User, group_id: int) -> list[int]:
    group, _ = await membership(session, group_id, user.id)
    if group.owner_id != user.id:
        raise ServiceError("forbidden", 403)
    ids = await member_ids(session, group_id)
    await delete_group(session, settings, group)
    return ids


# ----------------------------------------------------------------- messages

async def store(session: AsyncSession, *, message_id: int, group_id: int, sender_id: int, kind: str, text: str = "",
                media: str | None = None, duration: float | None = None, reply: dict | None = None) -> None:
    session.add(GroupMessage(
        id=message_id, group_id=group_id, sender_id=sender_id, kind=kind, text=text or "", media=media,
        duration=duration, reply=json.dumps(reply, ensure_ascii=False) if reply else None,
    ))
    group = await session.get(ChatGroup, group_id)
    if group is not None:
        group.last_message_at = utcnow()
    await session.commit()


async def reply_target(session: AsyncSession, group_id: int, message_id: object) -> GroupMessage | None:
    if not isinstance(message_id, int) or isinstance(message_id, bool):
        return None
    row = await session.get(GroupMessage, message_id)
    return row if row is not None and row.group_id == group_id and row.kind != GROUP_MSG_SYSTEM else None


async def history(session: AsyncSession, settings: Settings, viewer: User, group_id: int, after: int = 0) -> list[dict]:
    await membership(session, group_id, viewer.id)
    since = chat_history_service.since_for(settings, viewer)
    rows = (await session.execute(
        select(GroupMessage)
        .where(GroupMessage.group_id == group_id, GroupMessage.id > after, GroupMessage.created_at >= since)
        .order_by(GroupMessage.id.desc()).limit(PAGE)
    )).scalars().all()
    return [message_payload(r, viewer.id) for r in reversed(rows)]


async def mark_read(session: AsyncSession, user: User, group_id: int, message_id: int) -> None:
    _, member = await membership(session, group_id, user.id)
    if isinstance(message_id, int) and message_id > member.last_read_id:
        member.last_read_id = message_id
        await session.commit()


async def unsend(session: AsyncSession, settings: Settings, user: User, group_id: int, ids: list) -> list[int]:
    """Delete messages for everyone: own ones within an hour; the owner any message. -> deleted ids"""
    group, _ = await membership(session, group_id, user.id)
    now = utcnow()
    done: list[int] = []
    files: list[str] = []
    for mid in (ids if isinstance(ids, list) else [])[:100]:
        if not isinstance(mid, int) or isinstance(mid, bool):
            continue
        row = await session.get(GroupMessage, mid)
        if row is None or row.group_id != group_id or row.kind == GROUP_MSG_SYSTEM:
            continue
        own_recent = row.sender_id == user.id and (now - _aware(row.created_at)).total_seconds() <= UNSEND_WINDOW
        if not (own_recent or group.owner_id == user.id):
            continue
        if row.media:
            files.append(row.media)
        await session.delete(row)
        done.append(mid)
    if done:
        await session.commit()
    for name in files:
        media_service.delete_file(settings, "chat", name)
    return done


async def cleanup(session: AsyncSession, settings: Settings, now: datetime | None = None) -> int:
    """Group messages nobody may see any more and their files. v17: a message stays while one
    member's tier still shows it (VIP: kept while the group lasts)."""
    now = now or utcnow()
    conds = []
    for hours, longer in chat_history_service.tier_windows(settings):
        cutoff = now - timedelta(hours=hours)
        if not longer:
            conds.append(GroupMessage.created_at < cutoff)
            continue
        keep = select(ChatGroupMember.group_id).where(
            ChatGroupMember.user_id.in_(chat_history_service.paid_users(longer, now)))
        conds.append(and_(GroupMessage.created_at < cutoff, GroupMessage.group_id.not_in(keep)))
    if not conds:
        return 0
    rows = (await session.execute(
        select(GroupMessage.id, GroupMessage.media).where(or_(*conds)).limit(5000)
    )).all()
    if not rows:
        return 0
    await session.execute(delete(GroupMessage).where(GroupMessage.id.in_([r[0] for r in rows])))
    await session.commit()
    for _, name in rows:
        if name:
            media_service.delete_file(settings, "chat", name)
    return len(rows)


async def files_of_user(session: AsyncSession, user_id: int) -> list[str]:
    """Account deletion: files of the person's group messages (rows go with the user)."""
    return [n for n in (await session.execute(
        select(GroupMessage.media).where(GroupMessage.sender_id == user_id, GroupMessage.media.is_not(None))
    )).scalars() if n]


async def groups_of_user(session: AsyncSession, user_id: int) -> list[ChatGroup]:
    rows = await session.execute(
        select(ChatGroup).join(ChatGroupMember, ChatGroupMember.group_id == ChatGroup.id)
        .where(ChatGroupMember.user_id == user_id)
    )
    return list(rows.scalars())
