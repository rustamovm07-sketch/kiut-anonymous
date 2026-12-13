"""v21 study hub: study groups and shared learning resources.

- Resources are an https link or a short text note. There are no file uploads: storing student
  files would need malware scanning and copyright handling we do not have yet (docs/SECURITY.md).
- Links must be https and are shown with their domain, so a student sees where a link goes.
- The module is for learning together. Reports cover copyright, cheating material and unsafe links;
  three reports hide a resource until a moderator looks at it.
"""

from __future__ import annotations

from datetime import timedelta
from urllib.parse import urlsplit

from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.text import clean_text
from app.database.base import utcnow
from app.database.models import (
    RESOURCE_KINDS,
    STUDY_HIDDEN,
    STUDY_VISIBLE,
    StudyGroup,
    StudyMember,
    StudyResource,
    User,
)
from app.database.repositories import report_repo
from app.services import campus_reports, profile_service
from app.services.errors import ServiceError
from app.services.voice_service import clean_faculty

NAME_MIN, NAME_MAX = 3, 80
DESC_MAX = 1000
NOTE_MAX = 4000
GROUPS_PER_DAY = 3
RESOURCES_PER_DAY = 10
JOINED_MAX = 30
PAGE = 20


def _course(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= 6 else None


def _like(q: str) -> str | None:
    query = clean_text(q or "", 60).strip()
    return f"%{query.replace('%', '').replace('_', '')}%" if len(query) >= 2 else None


def clean_url(value: object) -> str:
    url = (value or "").strip() if isinstance(value, str) else ""
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.netloc or len(url) > 500 or any(c in url for c in " <>\"'"):
        raise ServiceError("study_bad_link", 400)
    return url


# ------------------------------------------------------------------ groups

async def create_group(session: AsyncSession, user: User, data: dict) -> StudyGroup:
    name = clean_text(data.get("name") or "", NAME_MAX)[:NAME_MAX].strip()
    if len(name) < NAME_MIN:
        raise ServiceError("study_name_short", 400)
    since = utcnow() - timedelta(days=1)
    made = await session.scalar(select(func.count(StudyGroup.id)).where(StudyGroup.created_by == user.id, StudyGroup.created_at >= since))
    if int(made or 0) >= GROUPS_PER_DAY:
        raise ServiceError("study_limit", 429)
    group = StudyGroup(
        name=name,
        subject=clean_text(data.get("subject") or "", 80)[:80].strip(),
        faculty=clean_faculty(data.get("faculty")),
        course=_course(data.get("course")),
        description=clean_text(data.get("description") or "", DESC_MAX)[:DESC_MAX].strip(),
        members=1, status=STUDY_VISIBLE, created_by=user.id,
    )
    session.add(group)
    await session.flush()
    session.add(StudyMember(group_id=group.id, user_id=user.id))
    await session.commit()
    return group


async def _joined(session: AsyncSession, user: User, ids: list[int]) -> set[int]:
    if not ids:
        return set()
    rows = await session.execute(select(StudyMember.group_id).where(StudyMember.user_id == user.id, StudyMember.group_id.in_(ids)))
    return set(rows.scalars())


def group_card(g: StudyGroup, joined: bool, owner: bool = False) -> dict:
    return {"id": g.id, "name": g.name, "subject": g.subject, "faculty": g.faculty, "course": g.course,
            "description": g.description, "members": g.members, "joined": joined, "owner": owner,
            "created": g.created_at.isoformat()}


async def groups(session: AsyncSession, user: User, faculty: str = "", course: int | None = None, q: str = "",
                 mine: bool = False, offset: int = 0, limit: int = PAGE) -> dict:
    offset, limit = max(0, offset), max(1, min(limit, 50))
    conds = [StudyGroup.status == STUDY_VISIBLE]
    if mine:
        conds.append(StudyGroup.id.in_(select(StudyMember.group_id).where(StudyMember.user_id == user.id)))
    if faculty and clean_faculty(faculty):
        conds.append(StudyGroup.faculty == faculty)
    if _course(course):
        conds.append(StudyGroup.course == course)
    like = _like(q)
    if like:
        conds.append(or_(StudyGroup.name.ilike(like), StudyGroup.subject.ilike(like)))
    rows = list((await session.execute(select(StudyGroup).where(*conds).order_by(StudyGroup.members.desc(), StudyGroup.id.desc())
                                       .offset(offset).limit(limit + 1))).scalars())
    more = len(rows) > limit
    rows = rows[:limit]
    joined = await _joined(session, user, [g.id for g in rows])
    return {"items": [group_card(g, g.id in joined, g.created_by == user.id) for g in rows],
            "next": offset + limit if more else None}


async def get_group(session: AsyncSession, group_id: int) -> StudyGroup:
    group = await session.get(StudyGroup, group_id)
    if group is None or group.status != STUDY_VISIBLE:
        raise ServiceError("not_found", 404)
    return group


async def join(session: AsyncSession, user: User, group_id: int) -> dict:
    group = await get_group(session, group_id)
    count = await session.scalar(select(func.count(StudyMember.id)).where(StudyMember.user_id == user.id))
    if int(count or 0) >= JOINED_MAX:
        raise ServiceError("study_limit", 429)
    session.add(StudyMember(group_id=group.id, user_id=user.id))
    try:
        await session.flush()
    except IntegrityError:
        await session.rollback()
        return group_card(await get_group(session, group_id), True, group.created_by == user.id)
    await session.execute(update(StudyGroup).where(StudyGroup.id == group.id).values(members=StudyGroup.members + 1))
    await session.commit()
    await session.refresh(group)
    return group_card(group, True, group.created_by == user.id)


async def leave(session: AsyncSession, user: User, group_id: int) -> dict:
    group = await get_group(session, group_id)
    member = await session.scalar(select(StudyMember).where(StudyMember.group_id == group.id, StudyMember.user_id == user.id))
    if member is not None:
        await session.delete(member)
        await session.execute(update(StudyGroup).where(StudyGroup.id == group.id, StudyGroup.members > 0)
                              .values(members=StudyGroup.members - 1))
        await session.commit()
        await session.refresh(group)
    return group_card(group, False, group.created_by == user.id)


# ------------------------------------------------------------------ resources

async def add_resource(session: AsyncSession, user: User, data: dict) -> StudyResource:
    kind = data.get("kind") if data.get("kind") in RESOURCE_KINDS else "link"
    title = clean_text(data.get("title") or "", 120)[:120].strip()
    if len(title) < NAME_MIN:
        raise ServiceError("study_name_short", 400)
    since = utcnow() - timedelta(days=1)
    made = await session.scalar(select(func.count(StudyResource.id)).where(StudyResource.user_id == user.id, StudyResource.created_at >= since))
    if int(made or 0) >= RESOURCES_PER_DAY:
        raise ServiceError("study_limit", 429)
    group_id = data.get("group_id")
    if group_id is not None:
        if not isinstance(group_id, int):
            raise ServiceError("invalid", 400)
        await get_group(session, group_id)
        if group_id not in await _joined(session, user, [group_id]):
            raise ServiceError("study_join_first", 403)
    url = clean_url(data.get("url")) if kind == "link" else None
    body = clean_text(data.get("body") or "", NOTE_MAX)[:NOTE_MAX].strip()
    if kind == "note" and len(body) < 10:
        raise ServiceError("study_note_short", 400)
    res = StudyResource(group_id=group_id, user_id=user.id, kind=kind, title=title,
                        subject=clean_text(data.get("subject") or "", 80)[:80].strip(),
                        faculty=clean_faculty(data.get("faculty")), course=_course(data.get("course")),
                        url=url, body=body, status=STUDY_VISIBLE)
    session.add(res)
    await session.commit()
    return res


async def _resource_cards(session: AsyncSession, rows: list[StudyResource], viewer: User) -> list[dict]:
    profiles = await profile_service.profiles_for(session, list({r.user_id for r in rows if r.user_id}))
    out = []
    for r in rows:
        p = profiles.get(r.user_id) if r.user_id else None
        out.append({
            "id": r.id, "group_id": r.group_id, "kind": r.kind, "title": r.title, "subject": r.subject,
            "faculty": r.faculty, "course": r.course, "url": r.url,
            "domain": urlsplit(r.url).netloc if r.url else None, "body": r.body,
            "author": (p.nickname if p is not None and p.nickname else None),
            "mine": r.user_id == viewer.id, "created": r.created_at.isoformat(),
        })
    return out


async def resources(session: AsyncSession, user: User, group_id: int | None = None, faculty: str = "",
                    course: int | None = None, q: str = "", offset: int = 0, limit: int = PAGE) -> dict:
    offset, limit = max(0, offset), max(1, min(limit, 50))
    conds = [StudyResource.status == STUDY_VISIBLE]
    if group_id is not None:
        await get_group(session, group_id)
        conds.append(StudyResource.group_id == group_id)
    if faculty and clean_faculty(faculty):
        conds.append(StudyResource.faculty == faculty)
    if _course(course):
        conds.append(StudyResource.course == course)
    like = _like(q)
    if like:
        conds.append(or_(StudyResource.title.ilike(like), StudyResource.subject.ilike(like)))
    rows = list((await session.execute(select(StudyResource).where(*conds).order_by(StudyResource.id.desc())
                                       .offset(offset).limit(limit + 1))).scalars())
    more = len(rows) > limit
    return {"items": await _resource_cards(session, rows[:limit], user), "next": offset + limit if more else None}


async def delete_resource(session: AsyncSession, user: User, resource_id: int) -> None:
    res = await session.get(StudyResource, resource_id)
    if res is None or res.user_id != user.id:
        raise ServiceError("not_found", 404)
    await session.delete(res)
    await session.commit()


async def report(session: AsyncSession, user: User, target: str, item_id: int) -> bool:
    model = {"resource": StudyResource, "group": StudyGroup}.get(target)
    if model is None:
        raise ServiceError("invalid", 400)
    item = await session.get(model, item_id)
    if item is None or item.status != STUDY_VISIBLE:
        raise ServiceError("not_found", 404)
    return await campus_reports.add(session, user, target, item)


async def moderation_queue(session: AsyncSession, limit: int = 50) -> dict:
    res = (await session.execute(select(StudyResource).where(or_(StudyResource.status == STUDY_HIDDEN, StudyResource.reports > 0))
                                 .order_by(StudyResource.reports.desc()).limit(limit))).scalars().all()
    grp = (await session.execute(select(StudyGroup).where(or_(StudyGroup.status == STUDY_HIDDEN, StudyGroup.reports > 0))
                                 .order_by(StudyGroup.reports.desc()).limit(limit))).scalars().all()
    return {"resources": list(res), "groups": list(grp)}


async def moderate(session: AsyncSession, staff: User, target: str, item_id: int, action: str) -> None:
    model = {"resource": StudyResource, "group": StudyGroup}.get(target)
    item = await session.get(model, item_id) if model is not None else None
    if item is None or action not in ("hide", "restore"):
        raise ServiceError("not_found" if item is None else "invalid", 404 if item is None else 400)
    if action == "hide":
        item.status = STUDY_HIDDEN
    else:
        item.status, item.reports = STUDY_VISIBLE, 0
        await campus_reports.clear(session, target, item.id)
    report_repo.add_admin_log(session, staff.telegram_id, f"study_{target}_{action}", None, f"id={item.id}")
    await session.commit()
