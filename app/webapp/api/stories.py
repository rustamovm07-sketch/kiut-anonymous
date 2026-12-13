"""v6: profile photo and 24-hour stories."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import BlockedUser, User
from app.database.repositories import user_repo
from app.services import admin_service, media_service, profile_service
from app.services.errors import ServiceError
from app.webapp.api.deps import Deps

logger = logging.getLogger(__name__)
FEED_USERS = 60


class ImageIn(BaseModel):
    image: str
    caption: str = ""


def build(deps: Deps) -> APIRouter:
    router = APIRouter(prefix="/api")
    settings = deps.settings
    hub = deps.hub
    notifier = deps.notifier

    async def hidden_for(session: AsyncSession, user_id: int) -> set[int]:
        rows = await session.execute(
            select(BlockedUser.blocker_id, BlockedUser.blocked_id).where(
                (BlockedUser.blocker_id == user_id) | (BlockedUser.blocked_id == user_id)
            )
        )
        return {b if a == user_id else a for a, b in rows}

    async def cards(session: AsyncSession, viewer: User, ids: list[int]) -> dict[int, dict]:
        if not ids:
            return {}
        profiles = await profile_service.profiles_for(session, ids + [viewer.id])
        mine = profile_service.interests_of(profiles.get(viewer.id))
        users = {u.id: u for u in (await session.execute(select(User).where(User.id.in_(ids)))).scalars()}
        out = {}
        for uid in ids:
            if uid in users:
                card = profile_service.public_card(profiles.get(uid), users[uid], mine)
                card["presence"] = hub.presence(uid) if hub is not None else "offline"
                out[uid] = card
        return out

    # ------------------------------------------------------------- photo

    @router.post("/me/photo")
    async def set_photo(body: ImageIn, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        url = await media_service.set_photo(session, settings, user, body.image)
        return {"photo": url}

    @router.post("/me/photo/delete")
    async def delete_photo(user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        await media_service.remove_photo(session, settings, user)
        return {"photo": None}

    # ----------------------------------------------------------- stories

    @router.get("/stories")
    async def feed(user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        """Everyone's live stories grouped by person: mine, then unseen first, friends first, newest."""
        hidden = await hidden_for(session, user.id)
        stories = await media_service.active_stories(session, hidden)
        marks = await media_service.my_story_marks(session, user.id, [s.id for s in stories])
        by_user: dict[int, list] = {}
        for s in sorted(stories, key=lambda x: x.created_at):
            by_user.setdefault(s.user_id, []).append(s)
        friends = set(await profile_service.friend_ids(session, user.id))
        mine = by_user.pop(user.id, [])
        groups = []
        for uid, items in by_user.items():
            unseen = any(s.id not in marks for s in items)
            groups.append((not unseen, uid not in friends, -items[-1].created_at.timestamp(), uid))
        groups.sort()
        ids = [g[3] for g in groups[:FEED_USERS]]
        people = await cards(session, user, ids + ([user.id] if mine else []))
        out = []
        for uid in ids:
            if uid not in people:
                continue
            items = by_user[uid]
            out.append({
                "user": people[uid],
                "friend": uid in friends,
                "unseen": any(s.id not in marks for s in items),
                "stories": [media_service.story_payload(s, s.id in marks, bool(marks.get(s.id) and marks[s.id].liked))
                            for s in items],
            })
        return {
            "mine": [media_service.story_payload(s, True, False, own=True) for s in mine],
            "me": people.get(user.id),
            "feed": out,
            "left_today": max(0, media_service.stories_per_day(settings, user) - await media_service.posted_today(session, user.id)),
            "per_day": media_service.stories_per_day(settings, user),
        }

    @router.post("/stories")
    async def post_story(body: ImageIn, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        story = await media_service.create_story(session, settings, user, body.image, body.caption)
        # Friends hear about it in the bot (at most one such note per friend per few hours: notifier side).
        friend_ids = await profile_service.friend_ids(session, user.id)
        if friend_ids and hasattr(notifier, "friend_story"):
            notifier.friend_story(user.id, friend_ids)
        return {"story": media_service.story_payload(story, True, False, own=True)}

    @router.post("/stories/{story_id}/view")
    async def view(story_id: int, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        await media_service.view_story(session, user, story_id)
        return {"ok": True}

    @router.post("/stories/{story_id}/like")
    async def like(story_id: int, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        story, liked = await media_service.like_story(session, user, story_id)
        if liked:
            owner_id = story.user_id
            if hub is not None and hub.is_online(owner_id):
                await hub.send(owner_id, {"type": "story_like", "story_id": story.id, "likes": story.likes})
            else:
                notifier.user(owner_id, "notify_story_like", kind="system")
        return {"liked": liked, "likes": story.likes}

    @router.get("/stories/{story_id}/viewers")
    async def viewers(story_id: int, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        data = await media_service.story_viewers(session, user, story_id)
        people = await cards(session, user, [v["id"] for v in data["items"]])
        data["items"] = [{**people[v["id"]], "liked": v["liked"], "at": v["at"]} for v in data["items"] if v["id"] in people]
        return data

    @router.post("/stories/{story_id}/delete")
    async def delete(story_id: int, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        staff = admin_service.can(user, settings, "moderate")
        await media_service.delete_story(session, settings, user, story_id, staff=staff)
        return {"ok": True}

    @router.post("/stories/{story_id}/report")
    async def report(story_id: int, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        story, hidden_now = await media_service.report_story(session, settings, user, story_id)
        if hidden_now:
            logger.info("story id=%s hidden after %s reports", story.id, story.reports)
            owner = await user_repo.get_by_id(session, story.user_id)
            if owner is not None and hasattr(notifier, "staff_text"):
                notifier.staff_text("admin_story_hidden", id=story.id, user=owner.id)
        return {"ok": True}

    return router


__all__ = ["build", "ServiceError"]
