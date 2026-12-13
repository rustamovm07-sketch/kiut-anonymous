"""v10.5 group chats (2-4 friends): list, create (Premium), members, history, read, delete.

Messages themselves go over the WebSocket ("group_message", see ChatHub); everything that
changes a group goes through here and is pushed to the open apps of the members.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import GroupMessage, User
from app.services import groupchat_service, profile_service
from app.webapp.api.deps import Deps


class GroupIn(BaseModel):
    title: str = ""
    emoji: str = ""
    members: list[int] = []


class RenameIn(BaseModel):
    title: str = ""
    emoji: str = ""


class IdsIn(BaseModel):
    ids: list[int] = []


class ReadIn(BaseModel):
    id: int = 0


def build(deps: Deps) -> APIRouter:
    router = APIRouter(prefix="/api")
    settings = deps.settings
    hub = deps.hub

    def new_id() -> int:
        return hub.next_id() if hub is not None else int(__import__("time").time() * 1000)

    async def people(session: AsyncSession, viewer: User, ids: list[int]) -> list[dict[str, Any]]:
        """The members as everyone in the group sees them (chat profile; never Telegram data)."""
        profiles = await profile_service.profiles_for(session, ids)
        users = {u.id: u for u in (await session.execute(select(User).where(User.id.in_(ids)))).scalars()}
        out = []
        for uid in ids:
            user = users.get(uid)
            if user is None:
                continue
            card = profile_service.public_card(profiles.get(uid), user)
            card["name"] = groupchat_service.name_of(profiles.get(uid), user)
            card["presence"] = hub.presence(uid) if hub is not None else "offline"
            card["me"] = uid == viewer.id
            out.append(card)
        return out

    async def changed(group_id: int, members: list[int], skip: int | None = None) -> None:
        if hub is None:
            return
        hub.group_changed(group_id)
        await hub.group_event(members, {"type": "group_update", "group_id": group_id}, skip=skip)

    async def push_system(session: AsyncSession, group_id: int, message_id: int, members: list[int]) -> None:
        row = await session.get(GroupMessage, message_id)
        if row is None or hub is None:
            return
        payload = {"type": "group_message", "group_id": group_id,
                   **groupchat_service.message_payload(row, 0)}
        await hub.group_event(members, payload)

    @router.get("/groups")
    async def my_groups(user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        items = await groupchat_service.my_groups(session, settings, user)
        return {
            "items": items,
            "can_create": groupchat_service.max_groups(settings, user) > 0,
            "limit": groupchat_service.max_groups(settings, user),
            "owned": sum(1 for g in items if g["is_owner"]),
            "max_members": settings.group_max_members,
        }

    @router.post("/groups")
    async def create(body: GroupIn, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        group = await groupchat_service.create(session, settings, user, body.title, body.emoji, body.members, new_id())
        ids = await groupchat_service.member_ids(session, group.id)
        await changed(group.id, ids, skip=user.id)
        return {"group": await groupchat_service.group_view(session, settings, group, user, ids=ids)}

    @router.get("/groups/{group_id}")
    async def detail(group_id: int, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        group, member = await groupchat_service.membership(session, group_id, user.id)
        ids = await groupchat_service.member_ids(session, group_id)
        return {
            "group": await groupchat_service.group_view(session, settings, group, user, member, ids),
            "people": await people(session, user, ids),
        }

    @router.get("/groups/{group_id}/messages")
    async def messages(group_id: int, after: int = 0, user: User = Depends(deps.member),
                       session: AsyncSession = Depends(deps.session)):
        from app.services import chat_history_service

        return {
            "items": await groupchat_service.history(session, settings, user, group_id, max(0, after)),
            "hours": chat_history_service.window_hours(settings, user),
        }

    @router.post("/groups/{group_id}/read")
    async def read(group_id: int, body: ReadIn, user: User = Depends(deps.member),
                   session: AsyncSession = Depends(deps.session)):
        await groupchat_service.mark_read(session, user, group_id, body.id)
        return {"ok": True}

    @router.post("/groups/{group_id}/members")
    async def add(group_id: int, body: IdsIn, user: User = Depends(deps.member),
                  session: AsyncSession = Depends(deps.session)):
        mark = new_id()
        added = await groupchat_service.add_members(session, settings, user, group_id, body.ids, new_id)
        ids = await groupchat_service.member_ids(session, group_id)
        await changed(group_id, ids)
        for row in list((await session.execute(
            select(GroupMessage.id).where(GroupMessage.group_id == group_id, GroupMessage.id > mark)
        )).scalars()):
            await push_system(session, group_id, row, ids)
        return {"added": added}

    async def remove(session: AsyncSession, user: User, group_id: int, target_id: int) -> dict:
        before = await groupchat_service.member_ids(session, group_id)
        mid = new_id()
        result = await groupchat_service.remove_member(session, settings, user, group_id, target_id, mid)
        if hub is not None:
            hub.group_changed(group_id)
            await hub.send(target_id, {"type": "group_removed", "group_id": group_id,
                                       "by": "you" if target_id == user.id else "owner"})
        rest = [uid for uid in before if uid != target_id]
        if not result["deleted"]:
            await changed(group_id, rest)
            await push_system(session, group_id, mid, rest)
        return result

    @router.post("/groups/{group_id}/members/{target_id}/remove")
    async def remove_member(group_id: int, target_id: int, user: User = Depends(deps.member),
                            session: AsyncSession = Depends(deps.session)):
        return await remove(session, user, group_id, target_id)

    @router.post("/groups/{group_id}/leave")
    async def leave(group_id: int, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        return await remove(session, user, group_id, user.id)

    @router.post("/groups/{group_id}/rename")
    async def rename(group_id: int, body: RenameIn, user: User = Depends(deps.member),
                     session: AsyncSession = Depends(deps.session)):
        mid = new_id()
        group = await groupchat_service.rename(session, user, group_id, body.title, body.emoji, mid)
        ids = await groupchat_service.member_ids(session, group_id)
        await changed(group_id, ids)
        await push_system(session, group_id, mid, ids)
        return {"title": group.title, "emoji": group.emoji}

    @router.post("/groups/{group_id}/delete")
    async def delete(group_id: int, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        ids = await groupchat_service.close_by_owner(session, settings, user, group_id)
        if hub is not None:
            hub.group_changed(group_id)
            await hub.group_event(ids, {"type": "group_removed", "group_id": group_id, "by": "deleted"}, skip=user.id)
        return {"ok": True}

    @router.post("/groups/{group_id}/messages/delete")
    async def delete_messages(group_id: int, body: IdsIn, user: User = Depends(deps.member),
                              session: AsyncSession = Depends(deps.session)):
        """Delete for everyone: own messages within an hour; the owner any message."""
        done = await groupchat_service.unsend(session, settings, user, group_id, body.ids)
        if done and hub is not None:
            ids = await groupchat_service.member_ids(session, group_id)
            await hub.group_event(ids, {"type": "group_unsend", "group_id": group_id, "ids": done})
        return {"deleted": done}

    return router
