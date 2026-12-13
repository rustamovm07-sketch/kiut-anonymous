"""Anonymous dating (18+)."""

from __future__ import annotations

import html

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import kiut
from app.database.models import DatingProfile, User
from app.services import dating_service
from app.webapp.api.deps import Deps


class ProfileIn(BaseModel):
    nickname: str
    age: int
    faculty: str | None = None
    interests: str = ""
    bio: str = ""
    confirm_18: bool = False


class HiddenIn(BaseModel):
    hidden: bool


class RateIn(BaseModel):
    profile_id: int
    liked: bool


class TargetIn(BaseModel):
    profile_id: int


class ReportIn(BaseModel):
    profile_id: int
    reason: str


def card(profile: DatingProfile) -> dict:
    return {
        "id": profile.id,
        "nickname": profile.nickname,
        "age": profile.age,
        "faculty": profile.faculty,
        "interests": profile.interests,
        "bio": profile.bio,
    }


def own_card(profile: DatingProfile) -> dict:
    return {**card(profile), "hidden": profile.is_hidden}


def build(deps: Deps) -> APIRouter:
    router = APIRouter(prefix="/api/dating")
    notifier = deps.notifier
    hub = deps.hub

    @router.get("/profile")
    async def get_profile(user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        profile = await dating_service.get_profile(session, user.id)
        return {
            "profile": own_card(profile) if profile else None,
            "faculties": list(dating_service.FACULTIES),
            "faculty_groups": kiut.groups_payload(),
            "likes_received": await dating_service.count_likes_received(session, user) if profile else 0,
            "premium": user.has_premium(),
        }

    @router.put("/profile")
    async def save_profile(
        body: ProfileIn, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)
    ):
        profile = await dating_service.save_profile(session, user, body.model_dump())
        return {"profile": own_card(profile)}

    @router.post("/profile/hidden")
    async def set_hidden(body: HiddenIn, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        profile = await dating_service.set_hidden(session, user, body.hidden)
        return {"profile": own_card(profile)}

    @router.delete("/profile")
    async def delete_profile(user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        await dating_service.delete_profile(session, user)
        return {"ok": True}

    @router.get("/candidates")
    async def candidates(
        min_age: int | None = None,
        max_age: int | None = None,
        faculty: str | None = None,
        user: User = Depends(deps.member),
        session: AsyncSession = Depends(deps.session),
    ):
        if (min_age or max_age or faculty) and not user.has_premium():
            raise HTTPException(status_code=402, detail="premium_required")
        if await dating_service.get_profile(session, user.id) is None:
            raise HTTPException(status_code=409, detail="no_profile")
        items = await dating_service.candidates(session, user, 10, min_age, max_age, faculty or None)
        return {"items": [card(p) for p in items]}

    @router.post("/rate")
    async def rate(body: RateIn, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        result = await dating_service.rate(session, user, body.profile_id, body.liked)
        if result.mutual:
            notifier.user(result.target.user_id, "notify_dating_match", kind="matches",
                          nickname=html.escape(result.me.nickname))
        return {"mutual": result.mutual, "match": card(result.target) if result.mutual else None}

    @router.get("/matches")
    async def matches(user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        items = await dating_service.matches(session, user)
        return {"items": [{**card(p), "online": hub.is_online(p.user_id)} for p in items]}

    @router.get("/likes")
    async def likes(user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        if not user.has_premium():
            raise HTTPException(status_code=402, detail="premium_required")
        return {"items": [card(p) for p in await dating_service.likes_received(session, user)]}

    @router.post("/unmatch")
    async def unmatch(body: TargetIn, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        await dating_service.unmatch(session, user, body.profile_id)
        return {"ok": True}

    @router.post("/block")
    async def block(body: TargetIn, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        await dating_service.block(session, user, body.profile_id)
        return {"ok": True}

    @router.post("/report")
    async def report(body: ReportIn, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        status, _ = await dating_service.report(session, user, body.profile_id, body.reason)
        return {"status": status}

    return router
