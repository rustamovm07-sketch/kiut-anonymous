"""v24 Mafia (Mini App game) and "gift to everyone".

Students: see the game, join / leave the lobby, night move, vote, chat.
Admins ("mafia"): open a game (rewards, phase lengths, "tell everyone"), start it, skip / extend a
phase, take a player out, cancel; the points a group game winner gets; the list of past games.
Admins ("gift_all"): Premium days and / or points to everyone at once.
Every admin action is written to admin_logs.
"""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import User
from app.services import admin_service, gift_service, profile_service
from app.services.mafia_service import APP, settings_of
from app.webapp.api.deps import Deps

_RUNS: set[asyncio.Task] = set()  # running "gift to everyone" tasks (strong references)


def build(deps: Deps) -> APIRouter:
    router = APIRouter(prefix="/api")
    settings, hub = deps.settings, deps.hub
    engine = hub.mafia

    def host(user: User) -> bool:
        return admin_service.can(user, settings, "mafia")

    def state(user: User) -> dict:
        return engine.view(engine.room(APP), user.id, host(user))

    # ------------------------------------------------------------ students

    @router.get("/mafia")
    async def mafia(user: User = Depends(deps.member)):
        engine.watch(user.id, host(user))
        return state(user)

    @router.post("/mafia/join")
    async def mafia_join(user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        prof = await profile_service.get_profile(session, user.id)
        name = prof.nickname if prof is not None and prof.nickname else ""
        await engine.join(APP, user, name)
        engine.watch(user.id, host(user))
        return state(user)

    @router.post("/mafia/play")
    async def mafia_play(user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        """v24.2: everyone may play - join the open game or open one (the bot hosts it)."""
        prof = await profile_service.get_profile(session, user.id)
        name = prof.nickname if prof is not None and prof.nickname else ""
        await engine.play(user, name)
        engine.watch(user.id, host(user))
        return state(user)

    @router.get("/mafia/top")
    async def mafia_top(user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        return await engine.top(session, user_id=user.id)

    @router.post("/mafia/leave")
    async def mafia_leave(user: User = Depends(deps.member)):
        await engine.leave(APP, user.id)
        return state(user)

    @router.post("/mafia/act")
    async def mafia_act(body: dict, user: User = Depends(deps.member)):
        move = await engine.act(APP, user.id, body.get("seat"))
        return {**state(user), "move": move}  # "move": what the player learns (the detective's answer)

    @router.post("/mafia/vote")
    async def mafia_vote(body: dict, user: User = Depends(deps.member)):
        await engine.vote(APP, user.id, body.get("seat"))
        return state(user)

    @router.post("/mafia/say")
    async def mafia_say(body: dict, user: User = Depends(deps.member)):
        return {"msg": await engine.say(APP, user.id, body.get("text"), host(user))}

    # ------------------------------------------------------------ admins: the game

    @router.get("/admin/mafia")
    async def admin_mafia(user: User = Depends(deps.staff("mafia")), session: AsyncSession = Depends(deps.session)):
        groups = [r for r in engine.rooms.values() if r.chat_id is not None and r.live]
        return {
            "state": state(user),
            "history": await engine.history(session),
            "group_points": await engine.group_points(session),
            "group_games": len(groups),
            "group_players": sum(len(r.game.players) for r in groups),
        }

    @router.post("/admin/mafia")
    async def admin_mafia_create(body: dict, user: User = Depends(deps.staff("mafia"))):
        await engine.create(APP, settings_of(body), admin=user)
        engine.watch(user.id, True)
        return state(user)

    @router.post("/admin/mafia/start")
    async def admin_mafia_start(user: User = Depends(deps.staff("mafia"))):
        await engine.start(APP, admin=user)
        return state(user)

    @router.post("/admin/mafia/next")
    async def admin_mafia_next(user: User = Depends(deps.staff("mafia"))):
        await engine.next_phase(APP)
        return state(user)

    @router.post("/admin/mafia/extend")
    async def admin_mafia_extend(body: dict, user: User = Depends(deps.staff("mafia"))):
        seconds = body.get("seconds", 30)
        await engine.extend(APP, seconds if isinstance(seconds, int) and not isinstance(seconds, bool) else 30)
        return state(user)

    @router.post("/admin/mafia/kick")
    async def admin_mafia_kick(body: dict, user: User = Depends(deps.staff("mafia"))):
        await engine.kick(APP, body.get("seat"))
        return state(user)

    @router.post("/admin/mafia/cancel")
    async def admin_mafia_cancel(user: User = Depends(deps.staff("mafia"))):
        await engine.cancel(APP, admin=user)
        return state(user)

    @router.post("/admin/mafia/reveal")
    async def admin_mafia_reveal(body: dict, user: User = Depends(deps.staff("mafia"))):
        engine.set_reveal(user.id, bool(body.get("on")))
        return state(user)

    @router.post("/admin/mafia/group-points")
    async def admin_mafia_group_points(body: dict, user: User = Depends(deps.staff("mafia")),
                                       session: AsyncSession = Depends(deps.session)):
        return {"group_points": await engine.set_group_points(session, user, body.get("points"))}

    # ------------------------------------------------------------ admins: gift to everyone

    def _start_run(gift_id: int) -> None:
        task = asyncio.create_task(gift_service.run(deps.session_factory, deps.notifier, gift_id,
                                                    settings.broadcast_rate_per_second))
        _RUNS.add(task)
        task.add_done_callback(_RUNS.discard)

    @router.get("/admin/gift-all")
    async def admin_gift_all(segment: str = "all", user: User = Depends(deps.staff("gift_all")),
                             session: AsyncSession = Depends(deps.session)):
        return {"count": await gift_service.count(session, segment), "runs": await gift_service.runs(session),
                "segments": list(gift_service.SEGMENTS)}

    @router.post("/admin/gift-all")
    async def admin_gift_all_create(body: dict, user: User = Depends(deps.staff("gift_all")),
                                    session: AsyncSession = Depends(deps.session)):
        gift = await gift_service.create(session, settings, user, body)
        _start_run(gift.id)
        return {"gift": gift_service.card(gift)}

    @router.post("/admin/gift-all/{gift_id}/resume")
    async def admin_gift_all_resume(gift_id: int, user: User = Depends(deps.staff("gift_all")),
                                    session: AsyncSession = Depends(deps.session)):
        gift = await gift_service.resume(session, settings, user, gift_id)
        _start_run(gift.id)
        return {"gift": gift_service.card(gift)}

    return router
