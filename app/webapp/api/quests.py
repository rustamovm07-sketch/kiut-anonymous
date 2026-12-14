"""v23 bonus quests: students see and do them; admins create them, review screenshots and set
the daily reminder (every admin action is written to admin_logs)."""

from __future__ import annotations

import html

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import User
from app.services import quest_service
from app.webapp.api.deps import Deps


def build(deps: Deps) -> APIRouter:
    router = APIRouter(prefix="/api")
    settings, notifier, hub = deps.settings, deps.notifier, deps.hub

    def _bot():
        return getattr(hub, "bot", None)

    # ------------------------------------------------------------ students

    @router.get("/quests")
    async def quests(user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        return await quest_service.for_user(session, user)

    @router.post("/quests/reminders")
    async def quest_reminders(body: dict, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        return {"reminders": await quest_service.set_reminders(session, user, bool(body.get("on")))}

    @router.post("/quests/{quest_id}/claim")
    async def quest_claim(quest_id: int, body: dict, user: User = Depends(deps.member),
                          session: AsyncSession = Depends(deps.session)):
        image = body.get("image") if isinstance(body.get("image"), str) else None
        return await quest_service.claim(session, settings, user, quest_id, image, _bot())

    # ------------------------------------------------------------ admins

    @router.get("/admin/quests")
    async def admin_quests(user: User = Depends(deps.staff("quests")), session: AsyncSession = Depends(deps.session)):
        return await quest_service.admin_list(session, settings, user)

    async def _saved(session: AsyncSession, quest) -> dict:
        data = {"quest": quest_service.admin_card(quest)}
        if quest.verify == "auto":  # can the bot check this channel? (it must be an admin there)
            data["bot_admin"] = await quest_service.bot_is_admin(_bot(), quest.chat)
        return data

    @router.post("/admin/quests")
    async def admin_quest_create(body: dict, user: User = Depends(deps.staff("quests")),
                                 session: AsyncSession = Depends(deps.session)):
        return await _saved(session, await quest_service.save_quest(session, settings, user, body))

    @router.post("/admin/quests/reminder")
    async def admin_quest_reminder(body: dict, user: User = Depends(deps.staff("quests")),
                                   session: AsyncSession = Depends(deps.session)):
        return {"reminder": await quest_service.set_reminder_config(session, settings, user, body)}

    @router.get("/admin/quests/pending")
    async def admin_quest_pending(offset: int = 0, user: User = Depends(deps.staff("quests")),
                                  session: AsyncSession = Depends(deps.session)):
        return await quest_service.pending(session, settings, user, offset)

    @router.post("/admin/quests/claims/{claim_id}")
    async def admin_quest_review(claim_id: int, body: dict, user: User = Depends(deps.staff("quests")),
                                 session: AsyncSession = Depends(deps.session)):
        approve = bool(body.get("approve"))
        row, quest = await quest_service.review(session, settings, user, claim_id, approve, str(body.get("note") or ""))
        if notifier is None:
            pass
        elif approve:
            notifier.user(row.user_id, "notify_quest_approved", force=True, go="quests", title=html.escape(quest.title))
        else:
            notifier.user(row.user_id, "notify_quest_rejected", force=True, go="quests", title=html.escape(quest.title),
                          note=html.escape(row.note or "—"))
        return {"status": row.status}

    @router.post("/admin/quests/{quest_id}")
    async def admin_quest_edit(quest_id: int, body: dict, user: User = Depends(deps.staff("quests")),
                               session: AsyncSession = Depends(deps.session)):
        return await _saved(session, await quest_service.save_quest(session, settings, user, body, quest_id))

    @router.post("/admin/quests/{quest_id}/delete")
    async def admin_quest_delete(quest_id: int, user: User = Depends(deps.staff("quests")),
                                 session: AsyncSession = Depends(deps.session)):
        await quest_service.delete_quest(session, settings, user, quest_id)
        return {"ok": True}

    return router
