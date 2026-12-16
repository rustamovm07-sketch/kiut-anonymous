"""v24.1 anonymous questions in the Mini App: my link, my inbox, answer / hide / block / report."""

from __future__ import annotations

import html

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import User
from app.services import ask_service
from app.webapp.api.deps import Deps


def build(deps: Deps) -> APIRouter:
    router = APIRouter(prefix="/api")
    settings, notifier = deps.settings, deps.notifier

    @router.get("/ask")
    async def ask_inbox(offset: int = 0, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        return await ask_service.inbox(session, settings, user, offset)

    @router.post("/ask/read")
    async def ask_read(user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        await ask_service.mark_read(session, user)
        return {"ok": True}

    @router.post("/ask/toggle")
    async def ask_toggle(body: dict, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        return {"enabled": await ask_service.set_enabled(session, user, bool(body.get("on")))}

    @router.post("/ask/{message_id}/answer")
    async def ask_answer(message_id: int, body: dict, user: User = Depends(deps.member),
                         session: AsyncSession = Depends(deps.session)):
        msg = await ask_service.answer(session, user, message_id, body.get("text"))
        if notifier is not None and msg.sender_id is not None:
            notifier.user(msg.sender_id, "notify_ask_answer", kind="comments", force=True,
                          question=html.escape(msg.text), answer=html.escape(msg.answer), ask_answer=True)
        return {"item": ask_service.card(msg)}

    @router.post("/ask/{message_id}/hide")
    async def ask_hide(message_id: int, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        await ask_service.hide(session, user, message_id)
        return {"ok": True}

    @router.post("/ask/{message_id}/block")
    async def ask_block(message_id: int, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        await ask_service.block(session, user, message_id)
        return {"ok": True}

    @router.post("/ask/{message_id}/report")
    async def ask_report(message_id: int, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        msg = await ask_service.report(session, user, message_id)
        staff_text = getattr(notifier, "staff_text", None)
        if staff_text is not None:
            staff_text("admin_ask_report", id=msg.id, owner=user.id, sender=msg.sender_id or "—", text=html.escape(msg.text))
        return {"ok": True}

    return router
