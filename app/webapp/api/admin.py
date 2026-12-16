"""Admin panel API (role-gated). Every endpoint checks a permission server-side."""

from __future__ import annotations

import asyncio
import html
import logging

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import plans
from app.database.models import Poll, User
from app.services import admin_service, content_service, support_service
from app.services.moderation_service import BanOutcome
from app.webapp.api.content import poll_card
from app.webapp.api.deps import Deps, iso

logger = logging.getLogger(__name__)


class ModerateIn(BaseModel):
    approve: bool
    reason: str = ""


class ReportActionIn(BaseModel):
    action: str


class BanIn(BaseModel):
    duration: str
    reason: str = ""


class PremiumIn(BaseModel):
    days: int
    tier: str = "premium"  # v17: plus | pro | premium | premium_plus | vip | vip_plus


class CleanIn(BaseModel):
    kind: str
    days: int = 0


class RoleIn(BaseModel):
    role: str


class AdIn(BaseModel):
    title: str
    text: str
    url: str | None = None
    active: bool = True


class AdUpdateIn(BaseModel):
    active: bool | None = None
    delete: bool = False


class BroadcastIn(BaseModel):
    segment: str = "all"
    texts: dict[str, str]
    button: str = ""  # v24: "" | app | mafia | quests | premium | planner | campus | events


class MessageIn(BaseModel):
    text: str


class PointsIn(BaseModel):
    delta: int


class PinIn(BaseModel):
    pinned: bool


class AnnouncementIn(BaseModel):
    active: bool
    texts: dict[str, str]


class DesignLockIn(BaseModel):
    locked: bool


class WatchIn(BaseModel):
    on: bool


def build(deps: Deps) -> APIRouter:
    router = APIRouter(prefix="/api/admin")
    settings = deps.settings
    notifier = deps.notifier
    hub = deps.hub
    broadcast_tasks: set[asyncio.Task] = set()

    async def after_ban(outcome: BanOutcome | None) -> None:
        if outcome is None:
            return
        notifier.banned(outcome.user.id)
        await hub.on_user_removed(outcome.user.id, banned=True)

    @router.get("/me")
    async def me(user: User = Depends(deps.member)):
        # v21: any staff role (also the narrow organizer / university roles) - each section checks its own permission
        role = admin_service.role_of(user, settings)
        perms = admin_service.PERMISSIONS[role]
        if not perms:
            raise HTTPException(status_code=403, detail="forbidden")
        return {"role": role, "permissions": sorted(perms)}

    @router.get("/stats")
    async def stats(user: User = Depends(deps.staff("stats")), session: AsyncSession = Depends(deps.session)):
        return await admin_service.dashboard(session, hub.online_count())

    @router.get("/trends")
    async def trends(days: int = admin_service.TREND_DAYS, user: User = Depends(deps.staff("stats")),
                     session: AsyncSession = Depends(deps.session)):
        return await admin_service.trends(session, days)

    @router.get("/counts")
    async def counts(user: User = Depends(deps.staff("stats")), session: AsyncSession = Depends(deps.session)):
        from app.services import events_service, voice_service

        result = await admin_service.counts(session)
        # v21: waiting campus work (new Student Voice cases, proposed events)
        result["voice"] = await voice_service.count_open(session)
        result["events"] = await events_service.count_pending(session)
        if admin_service.can(user, deps.settings, "quests"):  # v23: quest screenshots to review
            from app.services import quest_service

            result["quests"] = await quest_service.pending_count(session)
        return result

    # ---------------------------------------------------------- support inbox (v7)

    def ticket_card(ticket, author: User, profile, identity: bool) -> dict:
        return {
            **support_service.own_card(ticket),
            "source": ticket.source,
            "user": admin_service.user_card(
                author, settings, profile, identity=identity,
                presence=hub.presence(author.id) if hub is not None else None,
            ),
        }

    @router.get("/support")
    async def support_inbox(
        status: str = "open",
        offset: int = 0,
        user: User = Depends(deps.staff("support")),
        session: AsyncSession = Depends(deps.session),
    ):
        page = await support_service.list_tickets(session, status[:12], min(max(offset, 0), 1_000_000))
        identity = admin_service.can(user, settings, "identity")
        return {
            "items": [ticket_card(tk, author, prof, identity) for tk, author, prof in page["rows"]],
            "total": page["total"],
            "next": page["next"],
            "open": await support_service.count_open(session),
        }

    @router.post("/support/{ticket_id}/answer")
    async def support_answer(
        ticket_id: int, body: MessageIn, user: User = Depends(deps.staff("support")),
        session: AsyncSession = Depends(deps.session),
    ):
        ticket = await support_service.answer_ticket(session, user.telegram_id, ticket_id, body.text)
        notifier.support_answer(ticket.id)
        return {"ticket": support_service.own_card(ticket)}

    @router.post("/support/{ticket_id}/close")
    async def support_close(
        ticket_id: int, user: User = Depends(deps.staff("support")), session: AsyncSession = Depends(deps.session)
    ):
        ticket = await support_service.close_ticket(session, user.telegram_id, ticket_id)
        return {"ticket": support_service.own_card(ticket)}

    @router.post("/support/{ticket_id}/reopen")
    async def support_reopen(
        ticket_id: int, user: User = Depends(deps.staff("support")), session: AsyncSession = Depends(deps.session)
    ):
        ticket = await support_service.reopen_ticket(session, user.telegram_id, ticket_id)
        return {"ticket": support_service.own_card(ticket)}

    # ---------------------------------------------------------- content queue

    @router.get("/queue")
    async def queue(user: User = Depends(deps.staff("moderate")), session: AsyncSession = Depends(deps.session)):
        posts, polls = await content_service.pending_queue(session)
        return {
            "posts": [
                {"id": p.id, "kind": p.kind, "section": p.section, "text": p.text, "author": p.author_id,
                 "created": iso(p.created_at)}
                for p in posts
            ],
            "polls": [{**poll_card(v), "author": v.poll.author_id} for v in polls],
        }

    @router.post("/queue/{target}/{item_id}")
    async def moderate(
        target: str,
        item_id: int,
        body: ModerateIn,
        user: User = Depends(deps.staff("moderate")),
        session: AsyncSession = Depends(deps.session),
    ):
        obj = await admin_service.moderate(session, settings, user, target, item_id, body.approve, body.reason)
        notify_author(obj, body.approve)
        return {"ok": True, "status": obj.status}

    def notify_author(obj, approved: bool) -> None:
        if obj.author_id is None:
            return
        kind = "poll" if isinstance(obj, Poll) else "post"
        key = f"notify_{kind}_{'approved' if approved else 'rejected'}"
        notifier.user(obj.author_id, key)

    @router.post("/comments/{comment_id}/remove")
    async def remove_comment(
        comment_id: int, user: User = Depends(deps.staff("moderate")), session: AsyncSession = Depends(deps.session)
    ):
        await admin_service.remove_comment(session, settings, user, comment_id)
        return {"ok": True}

    @router.post("/posts/{post_id}/remove")
    async def remove_post(
        post_id: int, user: User = Depends(deps.staff("moderate")), session: AsyncSession = Depends(deps.session)
    ):
        await admin_service.remove_post(session, settings, user, post_id)
        return {"ok": True}

    # ---------------------------------------------------------------- reports

    @router.get("/reports")
    async def reports(user: User = Depends(deps.staff("reports")), session: AsyncSession = Depends(deps.session)):
        return {"items": await admin_service.list_reports(session)}

    @router.post("/reports/{report_id}")
    async def resolve(
        report_id: int,
        body: ReportActionIn,
        user: User = Depends(deps.staff("reports")),
        session: AsyncSession = Depends(deps.session),
    ):
        outcome = await admin_service.resolve_report(session, settings, user, report_id, body.action)
        await after_ban(outcome)
        return {"ok": True}

    # ------------------------------------------------------------------ users

    def presence_of(user_id: int) -> str:
        return hub.presence(user_id) if hub is not None else "offline"

    @router.get("/users")
    async def users(
        q: str = "",
        filter: str = "all",
        offset: int = 0,
        user: User = Depends(deps.staff("users")),
        session: AsyncSession = Depends(deps.session),
    ):
        """Every profile that joined the bot (paged), with search and quick filters."""
        online = set(hub.online_ids()) if hub is not None else set()
        page = await admin_service.list_users(
            session, settings, query=q[:64], filt=filter[:16], offset=min(max(offset, 0), 1_000_000), online_ids=online
        )
        identity = admin_service.can(user, settings, "identity")
        return {
            "items": [
                admin_service.user_card(u, settings, p, identity=identity, presence=presence_of(u.id))
                for u, p in page["pairs"]
            ],
            "total": page["total"],
            "next": page["next"],
            "online": len(online),
            "filters": list(admin_service.USER_FILTERS),
        }

    @router.get("/users/{user_id}")
    async def user_detail(
        user_id: int, user: User = Depends(deps.staff("users")), session: AsyncSession = Depends(deps.session)
    ):
        target = await admin_service.get_target(session, user_id)
        return {"user": await admin_service.user_details(session, settings, user, target, presence_of(target.id))}

    @router.post("/users/{user_id}/ban")
    async def ban(
        user_id: int, body: BanIn, user: User = Depends(deps.staff("ban")), session: AsyncSession = Depends(deps.session)
    ):
        target = await admin_service.get_target(session, user_id)
        outcome = await admin_service.ban(session, settings, user, target, body.duration, body.reason)
        await after_ban(outcome)
        return {"user": admin_service.user_card(target, settings)}

    @router.post("/users/{user_id}/unban")
    async def unban(user_id: int, user: User = Depends(deps.staff("ban")), session: AsyncSession = Depends(deps.session)):
        target = await admin_service.get_target(session, user_id)
        await admin_service.unban(session, settings, user, target)
        notifier.user(target.id, "notify_unbanned", force=True)
        return {"user": admin_service.user_card(target, settings)}

    @router.post("/users/{user_id}/premium")
    async def premium(
        user_id: int, body: PremiumIn, user: User = Depends(deps.staff("premium")), session: AsyncSession = Depends(deps.session)
    ):
        target = await admin_service.get_target(session, user_id)
        await admin_service.set_premium(session, settings, user, target, body.days, body.tier[:16])
        if body.days > 0:
            from app.localization import t

            tier_name = t(target.language or "uz", f"app_tier_{plans.tier_of(target)}")
            notifier.user(target.id, "notify_tier_gift", force=True, days=body.days, tier=html.escape(tier_name))
        await hub.refresh_prefs(target.id)
        return {"user": admin_service.user_card(target, settings)}

    @router.post("/users/{user_id}/message")
    async def message_user(
        user_id: int, body: MessageIn, user: User = Depends(deps.staff("message")), session: AsyncSession = Depends(deps.session)
    ):
        if getattr(notifier, "bot", None) is None:
            raise HTTPException(status_code=503, detail="bot_unavailable")
        target = await admin_service.get_target(session, user_id)
        text = await admin_service.log_message(session, settings, user, target, body.text)
        # Sent by the bot as "message from the KIUT Anonymous team"; the staff member stays anonymous.
        notifier.user(target.id, "notify_admin_message", force=True, text=html.escape(text))
        return {"ok": True}

    @router.post("/users/{user_id}/points")
    async def points(
        user_id: int, body: PointsIn, user: User = Depends(deps.staff("points")), session: AsyncSession = Depends(deps.session)
    ):
        target = await admin_service.get_target(session, user_id)
        await admin_service.adjust_points(session, settings, user, target, body.delta)
        return {"user": admin_service.user_card(target, settings)}

    @router.post("/users/{user_id}/role")
    async def role(
        user_id: int, body: RoleIn, user: User = Depends(deps.staff("roles")), session: AsyncSession = Depends(deps.session)
    ):
        target = await admin_service.get_target(session, user_id)
        await admin_service.set_role(session, settings, user, target, body.role)
        return {"user": admin_service.user_card(target, settings)}

    # ------------------------------------------------------------ v10 designs

    @router.post("/users/{user_id}/design")
    async def design_lock(
        user_id: int, body: DesignLockIn, user: User = Depends(deps.staff("design")),
        session: AsyncSession = Depends(deps.session),
    ):
        """One tap: the person's app switches to "minimal" at once (and stays there while locked)."""
        target = await admin_service.get_target(session, user_id)
        view = await admin_service.set_design_lock(session, settings, user, target, body.locked)
        await hub.push_design(target.id, view)
        return {"design": view}

    @router.post("/designs/reset")
    async def designs_reset(user: User = Depends(deps.staff("design")), session: AsyncSession = Depends(deps.session)):
        """Everyone back to "minimal" (Premium people may choose again later)."""
        changed = await admin_service.reset_designs(session, settings, user)
        await hub.broadcast_design_reset()
        return {"changed": changed}

    # --------------------------------------------------------- v10 chat control

    async def live_members(session: AsyncSession, match_id: int) -> tuple[int, ...]:
        match, a, b = await admin_service.chat_members(session, match_id)
        if match.status != "active":
            raise HTTPException(status_code=409, detail="chat_ended")
        return tuple(u.id for u in (a, b) if u is not None)

    @router.get("/users/{user_id}/chats")
    async def user_chats(user_id: int, user: User = Depends(deps.staff("chats")), session: AsyncSession = Depends(deps.session)):
        target = await admin_service.get_target(session, user_id)
        items = await admin_service.user_chats(session, settings, user, target)
        for item in items:
            p = item["partner"]
            item["partner_presence"] = presence_of(p["id"]) if p else "offline"
        groups = await admin_service.user_groups(session, settings, user, target)  # v10.5
        return {"items": items, "groups": groups, "presence": presence_of(target.id)}

    @router.get("/chats")
    async def all_chats(q: str = "", offset: int = 0, user: User = Depends(deps.staff("chats")),
                        session: AsyncSession = Depends(deps.session)):
        """v17: every running chat, searchable - staff open any of them from the chat tab."""
        page = await admin_service.active_chats(session, settings, user, q[:64], min(max(offset, 0), 1_000_000))
        for item in page["items"]:
            for side in ("a", "b"):
                if item[side]:
                    item[side]["presence"] = presence_of(item[side]["id"])
        return page

    @router.post("/users/{user_id}/chat")
    async def staff_chat(user_id: int, user: User = Depends(deps.staff("chats")),
                         session: AsyncSession = Depends(deps.session)):
        """v17: open a chat with anyone. They see "🛡 KIUT Administration" as the partner."""
        target = await admin_service.get_target(session, user_id)
        await admin_service.log_staff_chat(session, settings, user, target)
        match_id = await hub.staff_chat(user.id, target.id)
        if match_id is None:
            raise HTTPException(status_code=409, detail="unavailable")
        return {"match_id": match_id}

    # ------------------------------------------------------------ v17 maintenance

    @router.get("/maintenance")
    async def maintenance(user: User = Depends(deps.staff("cleanup")), session: AsyncSession = Depends(deps.session)):
        return {**await admin_service.storage_stats(session, settings, user), "cache": hub.cache_stats(),
                "kinds": list(admin_service.CLEAN_KINDS)}

    @router.post("/maintenance/cache")
    async def clear_cache(user: User = Depends(deps.staff("cleanup")), session: AsyncSession = Depends(deps.session)):
        """Drop what the server keeps in memory and rebuilds by itself (preferences, counters,
        old buffered messages of people who left, game decks, translations)."""
        cleared = hub.clear_caches()
        from app.localization import load_locale

        if hasattr(load_locale, "cache_clear"):
            load_locale.cache_clear()
            cleared["locales"] = 1
        if hasattr(deps.limiter, "reset"):
            cleared["rate_limits"] = await deps.limiter.reset()
        await admin_service.log_cache_clear(session, settings, user, str(cleared))
        return {"cleared": cleared}

    @router.post("/maintenance/clean")
    async def clean(body: CleanIn, user: User = Depends(deps.staff("cleanup")), session: AsyncSession = Depends(deps.session)):
        return await admin_service.clean_media(session, settings, user, body.kind[:16], body.days)

    @router.get("/groups/{group_id}")
    async def group_log(group_id: int, user: User = Depends(deps.staff("chats")), session: AsyncSession = Depends(deps.session)):
        return await admin_service.group_log(session, settings, user, group_id)

    @router.post("/groups/{group_id}/close")
    async def group_close(group_id: int, user: User = Depends(deps.staff("chats")),
                          session: AsyncSession = Depends(deps.session)):
        ids = await admin_service.close_group(session, settings, user, group_id)
        hub.group_changed(group_id)
        await hub.group_event(ids, {"type": "group_removed", "group_id": group_id, "by": "admin"})
        return {"ok": True}

    @router.get("/chats/{match_id}")
    async def chat_log(match_id: int, user: User = Depends(deps.staff("chats")), session: AsyncSession = Depends(deps.session)):
        return await admin_service.chat_log(session, settings, user, match_id)

    @router.post("/chats/{match_id}/watch")
    async def chat_watch(
        match_id: int, body: WatchIn, user: User = Depends(deps.staff("chats")), session: AsyncSession = Depends(deps.session)
    ):
        """Live view: new messages of this chat come to the admin's open app over the WebSocket."""
        if body.on:
            await live_members(session, match_id)
            await admin_service.log_chat_action(session, settings, user, match_id, "chat_watch")
        hub.watch(user.id, match_id, body.on)
        return {"ok": True, "on": body.on}

    @router.post("/chats/{match_id}/note")
    async def chat_note(
        match_id: int, body: MessageIn, user: User = Depends(deps.staff("chats")), session: AsyncSession = Depends(deps.session)
    ):
        """Write into a chat as the administration (both people see the admin label)."""
        members = await live_members(session, match_id)
        text = await admin_service.log_chat_action(session, settings, user, match_id, "chat_note", body.text)
        await hub.admin_note(match_id, members, text)
        return {"ok": True}

    @router.post("/chats/{match_id}/end")
    async def chat_end(match_id: int, user: User = Depends(deps.staff("chats")), session: AsyncSession = Depends(deps.session)):
        members = await live_members(session, match_id)
        await admin_service.log_chat_action(session, settings, user, match_id, "chat_end")
        await hub.admin_end(match_id, members)
        return {"ok": True}

    @router.post("/posts/{post_id}/pin")
    async def pin_post(
        post_id: int, body: PinIn, user: User = Depends(deps.staff("moderate")), session: AsyncSession = Depends(deps.session)
    ):
        post = await admin_service.pin_post(session, settings, user, post_id, body.pinned)
        return {"pinned": post.pinned_at is not None}

    # --------------------------------------------------------------- payments

    @router.get("/payments")
    async def payments(user: User = Depends(deps.staff("payments")), session: AsyncSession = Depends(deps.session)):
        return await admin_service.list_payments(session)

    # ----------------------------------------------------------- announcement

    @router.get("/announcement")
    async def get_announcement(user: User = Depends(deps.staff("announce")), session: AsyncSession = Depends(deps.session)):
        return {"announcement": await admin_service.get_announcement_config(session)}

    @router.post("/announcement")
    async def set_announcement(
        body: AnnouncementIn, user: User = Depends(deps.staff("announce")), session: AsyncSession = Depends(deps.session)
    ):
        data = await admin_service.set_announcement(session, settings, user, body.active, body.texts)
        return {"announcement": data}

    # -------------------------------------------------------------------- ads

    @router.get("/ads")
    async def ads(user: User = Depends(deps.staff("ads")), session: AsyncSession = Depends(deps.session)):
        return {"items": [admin_service.ad_card(a) for a in await admin_service.list_ads(session)]}

    @router.post("/ads")
    async def create_ad(body: AdIn, user: User = Depends(deps.staff("ads")), session: AsyncSession = Depends(deps.session)):
        ad = await admin_service.create_ad(session, settings, user, body.model_dump())
        return {"ad": admin_service.ad_card(ad)}

    @router.post("/ads/{ad_id}")
    async def update_ad(
        ad_id: int, body: AdUpdateIn, user: User = Depends(deps.staff("ads")), session: AsyncSession = Depends(deps.session)
    ):
        await admin_service.update_ad(session, settings, user, ad_id, body.active, body.delete)
        return {"ok": True}

    # -------------------------------------------------------------- broadcast

    @router.get("/broadcasts")
    async def broadcasts(user: User = Depends(deps.staff("broadcast")), session: AsyncSession = Depends(deps.session)):
        sizes = {segment: await admin_service.segment_size(session, segment) for segment in admin_service.SEGMENTS}
        items = [admin_service.broadcast_card(b) for b in await admin_service.list_broadcasts(session)]
        return {"items": items, "segments": sizes}

    @router.post("/broadcasts")
    async def broadcast(
        body: BroadcastIn, user: User = Depends(deps.staff("broadcast")), session: AsyncSession = Depends(deps.session)
    ):
        bot = getattr(notifier, "bot", None)
        if bot is None:
            raise HTTPException(status_code=503, detail="bot_unavailable")
        item = await admin_service.create_broadcast(session, settings, user, body.segment, body.texts, body.button)
        task = asyncio.create_task(
            admin_service.run_broadcast(bot, deps.session_factory, item.id, settings.broadcast_rate_per_second, settings)
        )
        broadcast_tasks.add(task)
        task.add_done_callback(broadcast_tasks.discard)
        return {"broadcast": admin_service.broadcast_card(item)}

    @router.post("/broadcasts/test")
    async def broadcast_test(
        body: BroadcastIn, user: User = Depends(deps.staff("broadcast")), session: AsyncSession = Depends(deps.session)
    ):
        """v24: the message goes to the admin only, exactly as everyone would get it."""
        bot = getattr(notifier, "bot", None)
        if bot is None:
            raise HTTPException(status_code=503, detail="bot_unavailable")
        return {"ok": await admin_service.test_broadcast(bot, session, settings, user, body.texts, body.button)}

    # ------------------------------------------------------------------- logs

    # ---------------------------------------------------------- growth (v8)

    @router.get("/growth")
    async def growth(user: User = Depends(deps.staff("growth")), session: AsyncSession = Depends(deps.session)):
        """Channel autopost, groups, inline polls, streaks and invite milestones."""
        from app.services import channel_service, group_service, inline_poll_service

        from app.services import ask_service

        return {
            "channel": await channel_service.overview(session, settings),
            "groups": await group_service.overview(session),
            "inline": await inline_poll_service.stats(session),
            "ask": await ask_service.stats(session),  # v24.1 anonymous questions (links, questions, new people)
            **await admin_service.growth_stats(session),
        }

    @router.post("/growth/channel/{post_id}/post")
    async def channel_post(
        post_id: int, user: User = Depends(deps.staff("growth")), session: AsyncSession = Depends(deps.session)
    ):
        from app.database.models import Post
        from app.services import channel_service

        bot = getattr(notifier, "bot", None)
        if bot is None:
            raise HTTPException(status_code=503, detail="bot_unavailable")
        post = await session.get(Post, post_id)
        if post is None:
            raise HTTPException(status_code=404, detail="not_found")
        await channel_service.publish(session, bot, settings, post, by_staff=user.telegram_id)
        from app.database.repositories import report_repo

        report_repo.add_admin_log(session, user.telegram_id, "channel_post", None, f"post:{post_id}")
        await session.commit()
        return {"ok": True}

    @router.post("/growth/channel/{post_id}/skip")
    async def channel_skip(
        post_id: int, user: User = Depends(deps.staff("growth")), session: AsyncSession = Depends(deps.session)
    ):
        from app.services import channel_service

        await channel_service.skip(session, post_id, by_staff=user.telegram_id)
        return {"ok": True}

    @router.get("/logs")
    async def logs(q: str = "", before: int | None = None, user: User = Depends(deps.staff("logs")),
                   session: AsyncSession = Depends(deps.session)):
        items = await admin_service.list_logs(session, 50, q, before)
        return {"items": items, "next": items[-1]["id"] if len(items) == 50 else None}

    # ------------------------------------------------------- v24 security / system health

    @router.get("/system")
    async def system(request: Request, user: User = Depends(deps.staff("security"))):
        from app.services import system_service

        return system_service.status(settings, hub, request.app.state.guard, request.app.state.errors)

    @router.post("/system/unblock")
    async def system_unblock(body: dict, request: Request, user: User = Depends(deps.staff("security")),
                             session: AsyncSession = Depends(deps.session)):
        from app.database.repositories import report_repo

        ip = str(body.get("ip") or "")[:64]
        done = request.app.state.guard.unblock(ip)
        report_repo.add_admin_log(session, user.telegram_id, "unblock_ip", None, ip)
        await session.commit()
        return {"ok": done}

    return router
