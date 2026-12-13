"""v7: write to the KIUT Anonymous team from the Mini App and read the answers."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import User
from app.services import support_service
from app.webapp.api.deps import Deps


class TicketIn(BaseModel):
    kind: str = "other"
    text: str


def build(deps: Deps) -> APIRouter:
    router = APIRouter(prefix="/api")
    notifier = deps.notifier

    @router.get("/support")
    async def my_tickets(user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        items = await support_service.my_tickets(session, user)
        return {"items": [support_service.own_card(t) for t in items]}

    @router.post("/support")
    async def create(body: TicketIn, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        ticket = await support_service.create_ticket(session, user, body.kind[:16], body.text[:4000], source="app")
        notifier.support_new(ticket.id)
        return {"ticket": support_service.own_card(ticket)}

    return router
