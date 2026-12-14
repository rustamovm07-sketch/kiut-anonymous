"""v21 campus API: Student Voice, events, student market, study hub, KIUT news.

Every student endpoint needs a registered, not banned member (deps.member). Every staff endpoint
checks its own permission (deps.staff("voice" | "voice_stats" | "events" | "market" | "study" | "news")),
so the narrow roles (organizer, university, uni_viewer) reach only their own part.
"""

from __future__ import annotations

import csv
import html
import io

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import User
from app.services import events_service, market_service, news_service, planner_service, study_service, voice_service
from app.services.errors import ServiceError
from app.webapp.api.deps import Deps


class VoiceIn(BaseModel):
    kind: str = "suggestion"
    category: str = "other"
    title: str
    text: str
    anonymous: bool = True
    faculty: str | None = None


class TextIn(BaseModel):
    text: str = ""


class VoiceStatusIn(BaseModel):
    status: str
    text: str = ""


class StatusIn(BaseModel):
    status: str


class ActionIn(BaseModel):
    action: str


class HiddenIn(BaseModel):
    hidden: bool


def _csv(rows: list[list[str]], name: str) -> Response:
    buf = io.StringIO()
    writer = csv.writer(buf)
    for row in rows:
        # neutralise spreadsheet formulas in user text (CSV injection)
        writer.writerow([("'" + c) if isinstance(c, str) and c[:1] in ("=", "+", "-", "@") else c for c in row])
    return Response("﻿" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})


def build(deps: Deps) -> APIRouter:
    router = APIRouter(prefix="/api")
    notifier = deps.notifier

    # ================================================================ campus tab (one request)

    @router.get("/campus")
    async def campus_home(user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        from app.core import kiut
        from app.database import models as m

        return {
            "news": (await news_service.latest(session, user.language or "uz", 0, 8))["items"],
            "events": (await events_service.upcoming(session, user, "all", 0, 3))["items"],
            "today": await planner_service.today(session, user),  # v22 student planner
            "options": {
                "faculties": list(kiut.FACULTY_CHOICES),
                "faculty_groups": kiut.groups_payload(),
                "voice_kinds": list(m.VOICE_KINDS),
                "voice_categories": list(m.VOICE_CATEGORIES),
                "event_categories": list(m.EVENT_CATEGORIES),
                "listing_categories": list(m.LISTING_CATEGORIES),
            },
        }

    # ================================================================ Student Voice

    @router.get("/voice")
    async def voice_mine(user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        cases = await voice_service.my_cases(session, user)
        return {"items": [await voice_service.own_card(session, c) for c in cases]}

    @router.post("/voice")
    async def voice_submit(body: VoiceIn, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        case = await voice_service.submit(session, user, kind=body.kind, category=body.category, title=body.title,
                                          text=body.text, anonymous=body.anonymous, faculty=body.faculty)
        return {"case": await voice_service.own_card(session, case)}

    @router.post("/voice/{case_id}/info")
    async def voice_info(case_id: int, body: TextIn, user: User = Depends(deps.member),
                         session: AsyncSession = Depends(deps.session)):
        case = await voice_service.add_info(session, user, case_id, body.text)
        return {"case": await voice_service.own_card(session, case)}

    @router.get("/admin/voice")
    async def voice_inbox(status: str = "open", category: str = "", offset: int = 0,
                          user: User = Depends(deps.staff("voice")), session: AsyncSession = Depends(deps.session)):
        page = await voice_service.list_cases(session, status, category, offset)
        return {"items": [await voice_service.staff_card(session, c) for c in page["items"]],
                "total": page["total"], "next": page["next"]}

    @router.get("/admin/voice/stats")
    async def voice_stats(days: int = 90, user: User = Depends(deps.staff("voice_stats")),
                          session: AsyncSession = Depends(deps.session)):
        return await voice_service.stats(session, days)

    @router.get("/admin/voice/export.csv")
    async def voice_export(days: int = 90, user: User = Depends(deps.staff("voice_stats")),
                           session: AsyncSession = Depends(deps.session)):
        from app.database.repositories import report_repo

        rows = await voice_service.export_rows(session, days)
        report_repo.add_admin_log(session, user.telegram_id, "voice_export", None, f"days={days} rows={len(rows) - 1}")
        await session.commit()
        return _csv(rows, "student-voice.csv")

    @router.get("/admin/voice/{case_id}")
    async def voice_case(case_id: int, user: User = Depends(deps.staff("voice")), session: AsyncSession = Depends(deps.session)):
        case = await voice_service.get_case(session, case_id)
        await voice_service.log_view(session, user, case)
        return {"case": await voice_service.staff_card(session, case, with_timeline=True)}

    @router.post("/admin/voice/{case_id}/status")
    async def voice_status(case_id: int, body: VoiceStatusIn, user: User = Depends(deps.staff("voice")),
                           session: AsyncSession = Depends(deps.session)):
        case = await voice_service.change_status(session, user, case_id, body.status, body.text)
        owner = await voice_service.owner_of(session, case.id)
        if owner is not None:
            # Only the case code: no staff name, no text in the Telegram message.
            notifier.user(owner, "notify_voice_status", code=case.code)
        return {"case": await voice_service.staff_card(session, case, with_timeline=True)}

    # ================================================================ events

    @router.get("/events")
    async def events_list(scope: str = "all", offset: int = 0, user: User = Depends(deps.member),
                          session: AsyncSession = Depends(deps.session)):
        return await events_service.upcoming(session, user, scope, offset)

    @router.post("/events")
    async def events_propose(body: dict, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        event = await events_service.propose(session, user, body)
        return {"event": events_service.card(event, 0, False)}

    @router.get("/events/{event_id}")
    async def events_detail(event_id: int, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        return {"event": await events_service.detail(session, user, event_id)}

    @router.post("/events/{event_id}/register")
    async def events_register(event_id: int, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        return {"event": await events_service.register(session, user, event_id)}

    @router.post("/events/{event_id}/cancel")
    async def events_cancel(event_id: int, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        return {"event": await events_service.cancel(session, user, event_id)}

    @router.get("/admin/events")
    async def events_staff(status: str = "pending", offset: int = 0, user: User = Depends(deps.staff("events")),
                           session: AsyncSession = Depends(deps.session)):
        return await events_service.staff_list(session, status, offset)

    @router.post("/admin/events")
    async def events_create(body: dict, user: User = Depends(deps.staff("events")), session: AsyncSession = Depends(deps.session)):
        event = await events_service.create(session, user, body)
        return {"event": events_service.card(event, 0, False)}

    @router.post("/admin/events/{event_id}")
    async def events_edit(event_id: int, body: dict, user: User = Depends(deps.staff("events")),
                          session: AsyncSession = Depends(deps.session)):
        event = await events_service.edit(session, user, event_id, body)
        return {"event": await events_service.detail(session, user, event.id, staff=True)}

    @router.post("/admin/events/{event_id}/status")
    async def events_status(event_id: int, body: StatusIn, user: User = Depends(deps.staff("events")),
                            session: AsyncSession = Depends(deps.session)):
        event = await events_service.set_status(session, user, event_id, body.status)
        if event.created_by and event.created_by != user.id and body.status in ("published", "rejected"):
            notifier.user(event.created_by, "notify_event_" + body.status, title=html.escape(event.title))
        return {"event": await events_service.detail(session, user, event.id, staff=True)}

    @router.get("/admin/events/{event_id}/attendance.csv")
    async def events_attendance(event_id: int, user: User = Depends(deps.staff("events")),
                                session: AsyncSession = Depends(deps.session)):
        return _csv(await events_service.attendance(session, user, event_id), f"event-{event_id}.csv")

    # ================================================================ market

    @router.get("/market")
    async def market_browse(category: str = "", q: str = "", offset: int = 0, user: User = Depends(deps.member),
                            session: AsyncSession = Depends(deps.session)):
        return await market_service.browse(session, user, category, q, offset)

    @router.get("/market/mine")
    async def market_mine(lf: int = -1, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        # v22.1: lf=1 lost & found only, lf=0 the market only, default both
        return {"items": await market_service.mine(session, user, None if lf < 0 else bool(lf))}

    @router.post("/market")
    async def market_create(body: dict, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        listing = await market_service.create(session, user, body)
        if body.get("photo"):  # v22.1: one photo, sent with the listing
            try:
                await market_service.set_photo(session, deps.settings, user, listing.id, body["photo"])
            except ServiceError:
                pass  # the listing is saved; the photo can be added again from its page
        # v22.1 lost & found: tell the authors of matching "lost" / "found" listings (max 5)
        matches = await market_service.similar(session, listing)
        if listing.category in market_service.LOST_FOUND:
            for other in matches:
                notifier.user(other.user_id, "notify_lf_match_" + listing.category, go="lost",
                              title=html.escape(listing.title))
        return {"id": listing.id, "matches": len(matches)}

    @router.get("/market/{listing_id}/similar")
    async def market_similar(listing_id: int, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        return {"items": await market_service.similar_cards(session, user, listing_id)}

    @router.post("/market/{listing_id}/photo")
    async def market_photo(listing_id: int, body: dict, user: User = Depends(deps.member),
                           session: AsyncSession = Depends(deps.session)):
        return {"photo": await market_service.set_photo(session, deps.settings, user, listing_id, body.get("image") or None)}

    @router.post("/market/{listing_id}")
    async def market_edit(listing_id: int, body: dict, user: User = Depends(deps.member),
                          session: AsyncSession = Depends(deps.session)):
        await market_service.edit(session, user, listing_id, body)
        return {"ok": True}

    @router.post("/market/{listing_id}/{action}")
    async def market_action(listing_id: int, action: str, user: User = Depends(deps.member),
                            session: AsyncSession = Depends(deps.session)):
        if action == "close":
            await market_service.close(session, user, listing_id)
        elif action == "renew":
            await market_service.renew(session, user, listing_id)
        elif action == "delete":
            await market_service.delete(session, user, listing_id, deps.settings)
        elif action == "report":
            return {"ok": True, "hidden": await market_service.report(session, user, listing_id, "other")}
        else:
            raise ServiceError("invalid", 400)
        return {"ok": True}

    @router.get("/admin/market")
    async def market_queue(user: User = Depends(deps.staff("market")), session: AsyncSession = Depends(deps.session)):
        rows = await market_service.moderation_queue(session)
        return {"items": await market_service.staff_cards(session, user, rows)}

    @router.post("/admin/market/{listing_id}")
    async def market_moderate(listing_id: int, body: ActionIn, user: User = Depends(deps.staff("market")),
                              session: AsyncSession = Depends(deps.session)):
        await market_service.moderate(session, user, listing_id, body.action)
        return {"ok": True}

    # ================================================================ study hub

    @router.get("/study/groups")
    async def study_groups(faculty: str = "", course: int | None = None, q: str = "", mine: bool = False, offset: int = 0,
                           user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        return await study_service.groups(session, user, faculty, course, q, mine, offset)

    @router.post("/study/groups")
    async def study_group_create(body: dict, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        group = await study_service.create_group(session, user, body)
        return {"group": study_service.group_card(group, True, True)}

    @router.post("/study/groups/{group_id}/{action}")
    async def study_group_action(group_id: int, action: str, user: User = Depends(deps.member),
                                 session: AsyncSession = Depends(deps.session)):
        if action == "join":
            return {"group": await study_service.join(session, user, group_id)}
        if action == "leave":
            return {"group": await study_service.leave(session, user, group_id)}
        if action == "report":
            return {"ok": True, "hidden": await study_service.report(session, user, "group", group_id)}
        raise ServiceError("invalid", 400)

    @router.get("/study/resources")
    async def study_resources(group_id: int | None = None, faculty: str = "", course: int | None = None, q: str = "",
                              offset: int = 0, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        return await study_service.resources(session, user, group_id, faculty, course, q, offset)

    @router.post("/study/resources")
    async def study_resource_add(body: dict, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        res = await study_service.add_resource(session, user, body)
        return {"id": res.id}

    @router.post("/study/resources/{resource_id}/{action}")
    async def study_resource_action(resource_id: int, action: str, user: User = Depends(deps.member),
                                    session: AsyncSession = Depends(deps.session)):
        if action == "delete":
            await study_service.delete_resource(session, user, resource_id)
            return {"ok": True}
        if action == "report":
            return {"ok": True, "hidden": await study_service.report(session, user, "resource", resource_id)}
        raise ServiceError("invalid", 400)

    @router.get("/admin/study")
    async def study_queue(user: User = Depends(deps.staff("study")), session: AsyncSession = Depends(deps.session)):
        q = await study_service.moderation_queue(session)
        return {
            "resources": [{**c, "reports": r.reports, "status": r.status}
                          for c, r in zip(await study_service._resource_cards(session, q["resources"], user), q["resources"])],
            "groups": [{**study_service.group_card(g, False), "reports": g.reports, "status": g.status} for g in q["groups"]],
        }

    @router.post("/admin/study/{target}/{item_id}")
    async def study_moderate(target: str, item_id: int, body: ActionIn, user: User = Depends(deps.staff("study")),
                             session: AsyncSession = Depends(deps.session)):
        await study_service.moderate(session, user, target, item_id, body.action)
        return {"ok": True}

    # ================================================================ v22 student planner (private)

    @router.get("/planner")
    async def planner(user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        return await planner_service.overview(session, user)

    @router.post("/planner/prefs")
    async def planner_prefs(body: dict, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        return {"prefs": planner_service.prefs_card(await planner_service.set_prefs(session, user, body))}

    @router.get("/planner/attendance")  # v23: attendance per subject + classes waiting for a mark
    async def planner_attendance(user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        return await planner_service.attendance(session, user)

    @router.post("/planner/attendance")
    async def planner_attendance_mark(body: dict, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        return {"status": await planner_service.mark_attendance(session, user, body)}

    @router.post("/planner/classes")
    async def planner_class_add(body: dict, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        return {"class": planner_service.class_card(await planner_service.add_class(session, user, body))}

    @router.post("/planner/classes/many")  # v22.1: the same class on several days
    async def planner_class_add_many(body: dict, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        return {"classes": [planner_service.class_card(e) for e in await planner_service.add_classes(session, user, body)]}

    # v22.1: share the timetable with classmates by a code (only the classes, never who shared them)
    @router.post("/planner/share")
    async def planner_share(body: dict, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        if body.get("stop"):
            await planner_service.stop_sharing(session, user)
            return {"code": None}
        return {"code": await planner_service.share(session, user, renew=bool(body.get("renew")))}

    @router.get("/planner/shared/{code}")
    async def planner_shared(code: str, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        return await planner_service.shared_preview(session, code)

    @router.post("/planner/shared/{code}/import")
    async def planner_import(code: str, body: dict, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        added = await planner_service.import_shared(session, user, code, replace=bool(body.get("replace")))
        return {"added": added}

    @router.post("/planner/classes/clear")
    async def planner_class_clear(user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        return {"removed": await planner_service.clear_classes(session, user)}

    @router.post("/planner/classes/{entry_id}")
    async def planner_class_edit(entry_id: int, body: dict, user: User = Depends(deps.member),
                                 session: AsyncSession = Depends(deps.session)):
        return {"class": planner_service.class_card(await planner_service.edit_class(session, user, entry_id, body))}

    @router.post("/planner/classes/{entry_id}/delete")
    async def planner_class_delete(entry_id: int, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        await planner_service.delete_class(session, user, entry_id)
        return {"ok": True}

    @router.post("/planner/tasks")
    async def planner_task_add(body: dict, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        return {"task": planner_service.task_card(await planner_service.add_task(session, user, body))}

    @router.post("/planner/tasks/{task_id}")
    async def planner_task_edit(task_id: int, body: dict, user: User = Depends(deps.member),
                                session: AsyncSession = Depends(deps.session)):
        return {"task": planner_service.task_card(await planner_service.edit_task(session, user, task_id, body))}

    @router.post("/planner/tasks/{task_id}/done")
    async def planner_task_done(task_id: int, body: dict, user: User = Depends(deps.member),
                                session: AsyncSession = Depends(deps.session)):
        task = await planner_service.set_done(session, user, task_id, bool(body.get("done", True)))
        return {"task": planner_service.task_card(task)}

    @router.post("/planner/tasks/{task_id}/delete")
    async def planner_task_delete(task_id: int, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        await planner_service.delete_task(session, user, task_id)
        return {"ok": True}

    # ================================================================ KIUT news

    @router.get("/news")
    async def news(lang: str = "", offset: int = 0, user: User = Depends(deps.member),
                   session: AsyncSession = Depends(deps.session)):
        return await news_service.latest(session, lang or user.language or "uz", offset)

    @router.get("/admin/news")
    async def news_staff(lang: str = "uz", offset: int = 0, user: User = Depends(deps.staff("news")),
                         session: AsyncSession = Depends(deps.session)):
        return await news_service.latest(session, lang, offset, staff=True)

    @router.post("/admin/news/refresh")
    async def news_refresh(user: User = Depends(deps.staff("news"))):
        return {"result": await news_service.refresh(deps.session_factory)}

    @router.post("/admin/news/{item_id}")
    async def news_hide(item_id: int, body: HiddenIn, user: User = Depends(deps.staff("news")),
                        session: AsyncSession = Depends(deps.session)):
        await news_service.set_hidden(session, item_id, body.hidden)
        return {"ok": True}

    return router
