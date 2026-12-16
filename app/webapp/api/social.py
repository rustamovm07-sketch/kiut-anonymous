"""Open chat profiles, people online, friends and chat ratings."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import BlockedUser, User
from app.database.repositories import user_repo
from app.services import luxe_service, media_service, profile_service
from app.core import kiut
from app.services.dating_service import FACULTIES
from app.services.errors import ServiceError
from app.webapp.api.deps import Deps, iso

ONLINE_LIST_LIMIT = 60


class RateIn(BaseModel):
    match_id: int
    value: int


class GiftIn(BaseModel):
    gift: str
    anonymous: bool = False
    count: int = 1  # v24.2: several at once (1..99)


class NoteIn(BaseModel):
    text: str = ""


class HideIn(BaseModel):
    ids: list[int] = []
    all: bool = False


def build(deps: Deps) -> APIRouter:
    router = APIRouter(prefix="/api")
    settings = deps.settings
    hub = deps.hub

    def presence(user_id: int) -> str:
        return hub.presence(user_id) if hub is not None else "offline"

    @router.get("/chats/{match_id}/messages")
    async def chat_messages(
        match_id: int, after: int = 0, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)
    ):
        """v9: the stored history of an active chat (last 24 h, Premium 5 days)."""
        from app.database.models import MATCH_ACTIVE
        from app.services import chat_history_service, chat_service

        match = await chat_service.get_match_for_participant(session, match_id, user.id)
        if match is None or match.status != MATCH_ACTIVE:
            raise ServiceError("not_found", 404)
        return {
            "items": await chat_history_service.history(session, settings, user, match_id, max(0, after)),
            "hours": chat_history_service.window_hours(settings, user),
        }

    @router.post("/chats/{match_id}/messages/hide")
    async def hide_messages(
        match_id: int, body: HideIn, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)
    ):
        """v10.5 "delete for me" (selected messages, or the whole chat): the partner keeps them."""
        from app.services import chat_history_service, chat_service

        match = await chat_service.get_match_for_participant(session, match_id, user.id)
        if match is None:
            raise ServiceError("not_found", 404)
        hidden = await chat_history_service.hide(session, settings, match, user.id, body.ids, body.all)
        return {"hidden": hidden}

    async def blocked_with(session: AsyncSession, user_id: int) -> set[int]:
        rows = await session.execute(
            select(BlockedUser.blocker_id, BlockedUser.blocked_id).where(
                (BlockedUser.blocker_id == user_id) | (BlockedUser.blocked_id == user_id)
            )
        )
        return {b if a == user_id else a for a, b in rows}

    async def cards(session: AsyncSession, viewer: User, ids: list[int]) -> list[dict[str, Any]]:
        if not ids:
            return []
        profiles = await profile_service.profiles_for(session, ids + [viewer.id])
        mine = profile_service.interests_of(profiles.get(viewer.id))
        users = {u.id: u for u in (await session.execute(select(User).where(User.id.in_(ids)))).scalars()}
        storied = await media_service.users_with_stories(session, ids)
        result = []
        for uid in ids:
            user = users.get(uid)
            if user is None:
                continue
            card = profile_service.public_card(profiles.get(uid), user, mine)
            card["presence"] = presence(uid)
            if not card.get("incognito"):
                card["has_story"] = uid in storied
            result.append(card)
        return result

    @router.get("/me/profile")
    async def my_profile(user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        profile = await profile_service.get_profile(session, user.id)
        show = await luxe_service.showcase(session, user, profile)
        return {
            "profile": profile_service.own_profile(profile, user),
            "showcase": show,
            "limits": await profile_service.limits(session, settings, user),
            "friends": show["friends"],
            "points": user.points,
            "options": {
                "avatars": list(profile_service.AVATARS),
                "premium_avatars": sorted(profile_service.PREMIUM_AVATARS),
                "colors": list(profile_service.COLORS),
                "interests": list(profile_service.INTERESTS),
                "max_interests": profile_service.MAX_INTERESTS,
                "faculties": list(FACULTIES),
                "faculty_groups": kiut.groups_payload(),  # v9: programmes grouped by faculty
                "moods": list(profile_service.MOODS),
                "looking_for": list(profile_service.LOOKING_FOR),
                "max_looking_for": profile_service.MAX_LOOKING_FOR,
                "covers": list(profile_service.COVERS),
                "premium_covers": sorted(profile_service.PREMIUM_COVERS),
                "frames": list(profile_service.FRAMES),
                "gifts": luxe_service.gift_catalog(user),
                "boost_cost": luxe_service.boost_cost(user),
                "boost_minutes": luxe_service.BOOST_MINUTES,
            },
        }

    @router.put("/me/profile")
    async def update_profile(
        body: dict[str, Any], user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)
    ):
        profile = await profile_service.update_profile(session, user, body)
        return {"profile": profile_service.own_profile(profile, user)}

    @router.get("/me/limits")
    async def my_limits(user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        return {
            **await profile_service.limits(session, settings, user),
            "searching": hub.searching_count() if hub is not None else 0,
            "online": hub.online_count() if hub is not None else 0,
        }

    @router.get("/people/online")
    async def people_online(user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        """Open profiles of people who have the app open now (incognito / hidden ones are left out)."""
        online = [uid for uid in (hub.online_ids() if hub is not None else []) if uid != user.id]
        if not online:
            return {"items": [], "online": hub.online_count() if hub is not None else 0}
        hidden = await blocked_with(session, user.id)
        profiles = await profile_service.profiles_for(session, online)
        users = {u.id: u for u in (await session.execute(select(User).where(User.id.in_(online)))).scalars()}
        visible = []
        for uid in online:
            prof, other = profiles.get(uid), users.get(uid)
            if other is None or not other.is_registered or uid in hidden or other.is_banned_now():
                continue
            # No profile yet / no nickname: still listed (shown as "Anonymous").
            if prof is not None and (not prof.visible_online or (prof.incognito and other.has_premium())):
                continue
            visible.append(uid)
        # Spotlight boosts first, then Premium profiles (a Premium perk), then people free to chat.
        visible.sort(key=lambda uid: (not profile_service.is_boosted(profiles.get(uid)),
                                      not users[uid].has_premium(), presence(uid) != "online"))
        items = await cards(session, user, visible[:ONLINE_LIST_LIMIT])
        return {"items": items, "online": hub.online_count() if hub is not None else 0}

    @router.get("/people/{user_id}")
    async def person(user_id: int, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        other = await user_repo.get_by_id(session, user_id)
        if other is None or not other.is_registered or other.is_banned_now() or user_id in await blocked_with(session, user.id):
            raise ServiceError("not_found", 404)
        items = await cards(session, user, [user_id])
        card = items[0]
        card["friend"] = await profile_service.is_friend(session, user.id, user_id)
        if not card.get("incognito"):
            profile = await profile_service.get_profile(session, user_id)
            card["showcase"] = await luxe_service.showcase(session, other, profile)
            if card["friend"] and (profile is None or profile.visible_online):
                card["seen"] = iso(other.last_active_at)
        # Private note (Premium) and the visit itself.
        card["note"] = await luxe_service.get_note(session, user.id, user_id) if user.has_premium() else None
        await luxe_service.record_view(session, user, user_id)
        return {"person": card}

    @router.post("/people/{user_id}/gift")
    async def gift(user_id: int, body: GiftIn, user: User = Depends(deps.member),
                   session: AsyncSession = Depends(deps.session)):
        row = await luxe_service.send_gift(session, user, user_id, body.gift, body.anonymous, body.count)
        if hub is not None:
            sender = None
            if not row.anonymous:
                other = await user_repo.get_by_id(session, user_id)
                sender = (await cards(session, other, [user.id]) or [None])[0]
            await hub.send(user_id, {"type": "gift", "gift": row.gift, "from": sender, "anonymous": row.anonymous,
                                     "count": body.count})
        return {"ok": True, "points": user.points, "gift": row.gift, "count": body.count}

    @router.put("/people/{user_id}/note")
    async def note(user_id: int, body: NoteIn, user: User = Depends(deps.member),
                   session: AsyncSession = Depends(deps.session)):
        return {"note": await luxe_service.set_note(session, user, user_id, body.text)}

    @router.get("/me/views")
    async def my_views(user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        data = await luxe_service.viewers(session, user)
        hidden = await blocked_with(session, user.id)
        ids = [v["id"] for v in data["items"] if v["id"] not in hidden]
        by_id = {c["id"]: c for c in await cards(session, user, ids)}
        data["items"] = [{**by_id[v["id"]], "viewed_at": v["at"]} for v in data["items"] if v["id"] in by_id]
        return data

    @router.get("/me/gifts")
    async def my_gifts(user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        inbox = await luxe_service.gift_inbox(session, user.id)
        senders = {c["id"]: c for c in await cards(session, user, sorted({g["from_id"] for g in inbox if g["from_id"]}))}
        for g in inbox:
            g["from"] = senders.get(g.pop("from_id"))
        return {"items": inbox, **await luxe_service.gift_shelf(session, user.id)}

    @router.post("/me/boost")
    async def my_boost(user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        profile = await luxe_service.boost(session, user)
        return {"boost_until": iso(profile.boost_until), "points": user.points, "cost": luxe_service.boost_cost(user)}

    @router.get("/me/spin")
    async def spin_status(user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        return await luxe_service.spin_status(session, user)

    @router.post("/me/spin")
    async def spin(user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        return await luxe_service.spin(session, user)

    @router.get("/leaderboard")
    async def leaderboard(kind: str = "rating", user: User = Depends(deps.member),
                          session: AsyncSession = Depends(deps.session)):
        rows = await luxe_service.leaderboard(session, kind)
        hidden = await blocked_with(session, user.id)
        rows = [(uid, score) for uid, score in rows if uid not in hidden]
        by_id = {c["id"]: c for c in await cards(session, user, [uid for uid, _ in rows])}
        items = [{**by_id[uid], "score": score, "me": uid == user.id} for uid, score in rows if uid in by_id]
        return {"kind": kind, "items": items}

    @router.get("/friends")
    async def friends(user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        ids = await profile_service.friend_ids(session, user.id)
        items = await cards(session, user, ids)
        order = {"online": 0, "searching": 1, "chat": 2, "offline": 3}
        items.sort(key=lambda c: order.get(c["presence"], 4))
        # "Last seen" for friends who show their online status.
        if items:
            profiles = await profile_service.profiles_for(session, ids)
            seen = {u.id: u.last_active_at for u in (await session.execute(select(User).where(User.id.in_(ids)))).scalars()}
            for c in items:
                prof = profiles.get(c["id"])
                if not c.get("incognito") and (prof is None or prof.visible_online) and c["id"] in seen:
                    c["seen"] = iso(seen[c["id"]])
        requests = await cards(session, user, await profile_service.friend_requests(session, user.id))
        return {
            "items": items,
            "requests": requests,
            "limit": profile_service.friends_limit(settings, user),
        }

    @router.post("/friends/{other_id}/add")
    async def add_friend(other_id: int, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        status = await profile_service.add_friend(session, settings, user, other_id)
        if hub is not None:
            card = (await cards(session, await user_repo.get_by_id(session, other_id), [user.id]) or [None])[0]
            kind = "friends" if status == "friends" else "friend_request"
            await hub.send(other_id, {"type": kind, "user": card})
        return {"status": status}

    @router.post("/friends/{other_id}/remove")
    async def remove_friend(other_id: int, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        await profile_service.remove_friend(session, user, other_id)
        return {"ok": True}

    @router.post("/chat/rate")
    async def rate(body: RateIn, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        await profile_service.rate_chat(session, user, body.match_id, body.value)
        return {"ok": True}

    return router
