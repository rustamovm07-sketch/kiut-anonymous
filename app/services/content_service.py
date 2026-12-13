"""Confessions, community posts, questions, comments, likes, polls, content reports.

Moderation model:
* new posts and polls are `pending` and invisible until a moderator approves;
* comments appear immediately but can be reported;
* CONTENT_AUTO_HIDE_REPORTS distinct reports hide a post/comment/poll until
  a moderator restores or removes it;
* authors are never revealed to other users (only moderators see the internal id).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import case, delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.text import clean_text, contains_link
from app.database.base import utcnow
from app.database.models import (
    COMMENT_DELETED,
    COMMENT_HIDDEN,
    COMMENT_VISIBLE,
    COMMUNITY_SECTIONS,
    KIND_COMMUNITY,
    POST_KINDS,
    REPORT_DISMISSED,
    REPORT_OPEN,
    REPORT_REASONS,
    REPORT_RESOLVED,
    STATUS_APPROVED,
    STATUS_DELETED,
    STATUS_HIDDEN,
    STATUS_PENDING,
    STATUS_REJECTED,
    TARGET_COMMENT,
    TARGET_POLL,
    TARGET_POST,
    AnonymousMatch,
    Poll,
    PollOption,
    PollVote,
    Post,
    PostComment,
    PostLike,
    Report,
    User,
)
from app.database.repositories import report_repo
from app.services.errors import ServiceError

logger = logging.getLogger(__name__)

POST_MIN, POST_MAX = 5, 2000
COMMENT_MAX = 500
POLL_Q_MIN, POLL_Q_MAX = 5, 300
POLL_OPT_MAX = 100
POLL_MIN_OPTIONS, POLL_MAX_OPTIONS = 2, 6
POLL_DURATIONS_DAYS = (0, 1, 3, 7)  # 0 = no end date
PAGE_SIZE = 20


# ----------------------------------------------------------------- helpers

def _check_text(text: str, min_len: int, max_len: int) -> str:
    if len(text) < min_len:
        raise ServiceError("too_short")
    if len(text) > max_len:
        raise ServiceError("too_long")
    if contains_link(text):
        raise ServiceError("links_blocked")
    return text


async def _submitted_last_day(session: AsyncSession, user_id: int, now: datetime) -> int:
    since = now - timedelta(hours=24)
    posts = await session.scalar(
        select(func.count(Post.id)).where(Post.author_id == user_id, Post.created_at >= since)
    )
    polls = await session.scalar(
        select(func.count(Poll.id)).where(Poll.author_id == user_id, Poll.created_at >= since)
    )
    return int(posts or 0) + int(polls or 0)


async def _check_limit(session: AsyncSession, settings: Settings, user: User, now: datetime) -> None:
    from app.core import plans

    limit = plans.of(settings, user).posts  # v17: by tier
    if await _submitted_last_day(session, user.id, now) >= limit:
        raise ServiceError("daily_limit", 429)


# ------------------------------------------------------------------- posts

async def create_post(
    session: AsyncSession, settings: Settings, user: User, kind: str, text: object, section: str | None
) -> Post:
    if kind not in POST_KINDS:
        raise ServiceError("invalid")
    if kind == KIND_COMMUNITY:
        if section not in COMMUNITY_SECTIONS:
            raise ServiceError("invalid")
    else:
        section = None
    body = _check_text(clean_text(text, POST_MAX), POST_MIN, POST_MAX)
    now = utcnow()
    await _check_limit(session, settings, user, now)
    post = Post(author_id=user.id, kind=kind, section=section, text=body, status=STATUS_PENDING, created_at=now)
    if not settings.post_premoderation:  # v8: published at once, reports hide bad posts
        post.status = STATUS_APPROVED
        post.published_at = now
    session.add(post)
    await session.commit()
    logger.info("post id=%s kind=%s %s", post.id, kind,
                "published" if post.status == STATUS_APPROVED else "submitted for moderation")
    return post


SORT_NEW = "new"
SORT_TOP = "top"
TOP_WINDOW_DAYS = 7


def _score():
    # A comment is worth two likes: it is a stronger signal of interest.
    return Post.likes_count + Post.comments_count * 2


async def feed(
    session: AsyncSession,
    viewer: User,
    kind: str,
    section: str | None,
    offset: int = 0,
    limit: int = PAGE_SIZE,
    sort: str = SORT_NEW,
) -> list[tuple[Post, bool]]:
    """Approved posts with "liked by viewer": newest first, or the most popular of the last week."""
    if kind not in POST_KINDS or sort not in (SORT_NEW, SORT_TOP):
        raise ServiceError("invalid")
    stmt = select(Post).where(Post.kind == kind, Post.status == STATUS_APPROVED)
    if kind == KIND_COMMUNITY and section:
        if section not in COMMUNITY_SECTIONS:
            raise ServiceError("invalid")
        stmt = stmt.where(Post.section == section)
    if sort == SORT_TOP:
        stmt = stmt.where(Post.published_at >= utcnow() - timedelta(days=TOP_WINDOW_DAYS))
        stmt = stmt.order_by(_score().desc(), Post.published_at.desc(), Post.id.desc())
    else:
        # Staff-pinned posts stay on top of the "new" feed.
        pinned_first = case((Post.pinned_at.is_not(None), 0), else_=1)
        stmt = stmt.order_by(pinned_first, Post.pinned_at.desc(), Post.published_at.desc(), Post.id.desc())
    stmt = stmt.offset(max(0, offset)).limit(min(limit, 50))
    posts = list((await session.execute(stmt)).scalars())
    liked = await _liked_ids(session, viewer.id, [p.id for p in posts])
    return [(p, p.id in liked) for p in posts]


async def trending(session: AsyncSession, viewer: User, limit: int = 8) -> list[tuple[Post, bool]]:
    """Most liked / discussed posts of the last 3 days (all kinds) for the home screen.

    Falls back to two weeks so a quiet campus still sees something."""
    posts: list[Post] = []
    for days in (3, 14):
        stmt = (
            select(Post)
            .where(
                Post.status == STATUS_APPROVED,
                Post.published_at >= utcnow() - timedelta(days=days),
                _score() > 0,
            )
            .order_by(_score().desc(), Post.published_at.desc())
            .limit(limit)
        )
        posts = list((await session.execute(stmt)).scalars())
        if len(posts) >= 3:
            break
    liked = await _liked_ids(session, viewer.id, [p.id for p in posts])
    return [(p, p.id in liked) for p in posts]


async def pulse(session: AsyncSession, day_start: datetime) -> dict:
    """Campus activity since `day_start` (Tashkent midnight): social proof on the home screen."""
    posts = await session.scalar(
        select(func.count(Post.id)).where(Post.status == STATUS_APPROVED, Post.published_at >= day_start)
    )
    comments = await session.scalar(
        select(func.count(PostComment.id)).where(
            PostComment.status == COMMENT_VISIBLE, PostComment.created_at >= day_start
        )
    )
    chats = await session.scalar(select(func.count(AnonymousMatch.id)).where(AnonymousMatch.started_at >= day_start))
    return {"posts_today": int(posts or 0), "comments_today": int(comments or 0), "chats_today": int(chats or 0)}


async def _liked_ids(session: AsyncSession, user_id: int, post_ids: list[int]) -> set[int]:
    if not post_ids:
        return set()
    rows = await session.execute(
        select(PostLike.post_id).where(PostLike.user_id == user_id, PostLike.post_id.in_(post_ids))
    )
    return set(rows.scalars())


async def get_visible_post(session: AsyncSession, viewer: User, post_id: int) -> Post:
    post = await session.get(Post, post_id)
    if post is None or post.status == STATUS_DELETED:
        raise ServiceError("not_found", 404)
    if post.status != STATUS_APPROVED and post.author_id != viewer.id:
        raise ServiceError("not_found", 404)
    return post


async def post_detail(session: AsyncSession, viewer: User, post_id: int) -> tuple[Post, bool, list[PostComment]]:
    post = await get_visible_post(session, viewer, post_id)
    liked = post.id in await _liked_ids(session, viewer.id, [post.id])
    rows = await session.execute(
        select(PostComment)
        .where(PostComment.post_id == post.id, PostComment.status == COMMENT_VISIBLE)
        .order_by(PostComment.created_at, PostComment.id)
        .limit(200)
    )
    return post, liked, list(rows.scalars())


async def my_posts(session: AsyncSession, user: User) -> list[Post]:
    rows = await session.execute(
        select(Post)
        .where(Post.author_id == user.id, Post.status != STATUS_DELETED)
        .order_by(Post.created_at.desc())
        .limit(50)
    )
    return list(rows.scalars())


async def toggle_like(session: AsyncSession, user: User, post_id: int) -> tuple[bool, int]:
    post = await get_visible_post(session, user, post_id)
    if post.status != STATUS_APPROVED:
        raise ServiceError("not_found", 404)
    result = await session.execute(
        delete(PostLike).where(PostLike.post_id == post.id, PostLike.user_id == user.id)
    )
    if result.rowcount:
        liked = False
        delta = -1
    else:
        session.add(PostLike(post_id=post.id, user_id=user.id))
        liked = True
        delta = 1
    await session.execute(update(Post).where(Post.id == post.id).values(likes_count=Post.likes_count + delta))
    try:
        await session.commit()
    except IntegrityError:  # double tap: the like already exists
        await session.rollback()
        liked, delta = True, 0
    count = await session.scalar(select(Post.likes_count).where(Post.id == post.id))
    return liked, max(0, int(count or 0))


async def add_comment(
    session: AsyncSession, user: User, post_id: int, text: object, reply_to: int | None = None
) -> tuple[PostComment, Post]:
    """`reply_to`: v9 - the comment this one answers (must be a visible comment of the same post)."""
    post = await get_visible_post(session, user, post_id)
    if post.status != STATUS_APPROVED:
        raise ServiceError("not_found", 404)
    body = _check_text(clean_text(text, COMMENT_MAX), 1, COMMENT_MAX)
    if reply_to is not None:
        target = await session.get(PostComment, reply_to)
        if target is None or target.post_id != post.id or target.status != COMMENT_VISIBLE:
            raise ServiceError("reply_gone", 404)
    comment = PostComment(post_id=post.id, author_id=user.id, text=body, reply_to_id=reply_to)
    session.add(comment)
    await session.execute(
        update(Post).where(Post.id == post.id).values(comments_count=Post.comments_count + 1)
    )
    await session.commit()
    await session.refresh(post)
    return comment, post


async def delete_own_post(session: AsyncSession, user: User, post_id: int) -> None:
    post = await session.get(Post, post_id)
    if post is None or post.author_id != user.id or post.status == STATUS_DELETED:
        raise ServiceError("not_found", 404)
    post.status = STATUS_DELETED
    await session.commit()


async def delete_own_comment(session: AsyncSession, user: User, comment_id: int) -> None:
    comment = await session.get(PostComment, comment_id)
    if comment is None or comment.author_id != user.id or comment.status == COMMENT_DELETED:
        raise ServiceError("not_found", 404)
    was_visible = comment.status == COMMENT_VISIBLE
    comment.status = COMMENT_DELETED
    if was_visible:
        await session.execute(
            update(Post).where(Post.id == comment.post_id).values(comments_count=Post.comments_count - 1)
        )
    await session.commit()


# ------------------------------------------------------------------- polls

async def create_poll(
    session: AsyncSession, settings: Settings, user: User, question: object, options: object, days: object
) -> Poll:
    q = _check_text(clean_text(question, POLL_Q_MAX), POLL_Q_MIN, POLL_Q_MAX)
    if not isinstance(options, list):
        raise ServiceError("invalid")
    cleaned: list[str] = []
    for raw in options:
        text = clean_text(raw, POLL_OPT_MAX)
        if text:
            _check_text(text, 1, POLL_OPT_MAX)
            if text.lower() not in {o.lower() for o in cleaned}:
                cleaned.append(text)
    if not POLL_MIN_OPTIONS <= len(cleaned) <= POLL_MAX_OPTIONS:
        raise ServiceError("poll_options")
    if days not in POLL_DURATIONS_DAYS:
        raise ServiceError("invalid")
    now = utcnow()
    await _check_limit(session, settings, user, now)
    # closes_at - created_at keeps the requested duration; moderate() restarts it on approval.
    closes_at = now + timedelta(days=int(days)) if days else None
    poll = Poll(author_id=user.id, question=q, status=STATUS_PENDING, created_at=now, closes_at=closes_at)
    if not settings.post_premoderation:  # v8: published at once
        poll.status = STATUS_APPROVED
        poll.published_at = now
    session.add(poll)
    await session.flush()
    for position, text in enumerate(cleaned):
        session.add(PollOption(poll_id=poll.id, position=position, text=text))
    await session.commit()
    return poll


def poll_is_open(poll: Poll, now: datetime | None = None) -> bool:
    return poll.status == STATUS_APPROVED and (poll.closes_at is None or poll.closes_at > (now or utcnow()))


async def _options(session: AsyncSession, poll_ids: list[int]) -> dict[int, list[PollOption]]:
    if not poll_ids:
        return {}
    rows = await session.execute(
        select(PollOption).where(PollOption.poll_id.in_(poll_ids)).order_by(PollOption.poll_id, PollOption.position)
    )
    result: dict[int, list[PollOption]] = {pid: [] for pid in poll_ids}
    for option in rows.scalars():
        result[option.poll_id].append(option)
    return result


async def _votes(session: AsyncSession, user_id: int, poll_ids: list[int]) -> dict[int, int]:
    if not poll_ids:
        return {}
    rows = await session.execute(
        select(PollVote.poll_id, PollVote.option_id).where(PollVote.user_id == user_id, PollVote.poll_id.in_(poll_ids))
    )
    return {poll_id: option_id for poll_id, option_id in rows}


@dataclass(slots=True)
class PollView:
    poll: Poll
    options: list[PollOption]
    voted_option: int | None
    mine: bool


async def list_polls(session: AsyncSession, viewer: User, offset: int = 0) -> list[PollView]:
    rows = await session.execute(
        select(Poll)
        .where(Poll.status == STATUS_APPROVED)
        .order_by(Poll.published_at.desc(), Poll.id.desc())
        .offset(max(0, offset))
        .limit(PAGE_SIZE)
    )
    polls = list(rows.scalars())
    return await _poll_views(session, viewer, polls)


async def _poll_views(session: AsyncSession, viewer: User, polls: list[Poll]) -> list[PollView]:
    ids = [p.id for p in polls]
    options = await _options(session, ids)
    votes = await _votes(session, viewer.id, ids)
    return [PollView(p, options.get(p.id, []), votes.get(p.id), p.author_id == viewer.id) for p in polls]


async def vote(session: AsyncSession, user: User, poll_id: int, option_id: int) -> PollView:
    poll = await session.get(Poll, poll_id)
    if poll is None or poll.status != STATUS_APPROVED:
        raise ServiceError("not_found", 404)
    if not poll_is_open(poll):
        raise ServiceError("poll_closed", 409)
    option = await session.get(PollOption, option_id)
    if option is None or option.poll_id != poll.id:
        raise ServiceError("invalid")
    session.add(PollVote(poll_id=poll.id, option_id=option.id, user_id=user.id))
    try:
        await session.flush()
    except IntegrityError:
        await session.rollback()
        raise ServiceError("already_voted", 409)
    await session.execute(
        update(PollOption).where(PollOption.id == option.id).values(votes_count=PollOption.votes_count + 1)
    )
    await session.execute(update(Poll).where(Poll.id == poll.id).values(total_votes=Poll.total_votes + 1))
    await session.commit()
    await session.refresh(poll)
    return (await _poll_views(session, user, [poll]))[0]


async def my_polls(session: AsyncSession, user: User) -> list[PollView]:
    rows = await session.execute(
        select(Poll).where(Poll.author_id == user.id, Poll.status != STATUS_DELETED).order_by(Poll.created_at.desc()).limit(30)
    )
    return await _poll_views(session, user, list(rows.scalars()))


async def delete_own_poll(session: AsyncSession, user: User, poll_id: int) -> None:
    poll = await session.get(Poll, poll_id)
    if poll is None or poll.author_id != user.id or poll.status == STATUS_DELETED:
        raise ServiceError("not_found", 404)
    poll.status = STATUS_DELETED
    await session.commit()


# ----------------------------------------------------------------- reports

@dataclass(slots=True)
class ContentReportResult:
    status: str  # created | duplicate
    report: Report | None = None
    hidden: bool = False


async def _content_target(session: AsyncSession, target_type: str, target_id: int):
    model = {TARGET_POST: Post, TARGET_COMMENT: PostComment, TARGET_POLL: Poll}.get(target_type)
    if model is None:
        raise ServiceError("invalid")
    obj = await session.get(model, target_id)
    visible = COMMENT_VISIBLE if target_type == TARGET_COMMENT else STATUS_APPROVED
    if obj is None or obj.status != visible:
        raise ServiceError("not_found", 404)
    return obj


async def report_content(
    session: AsyncSession, settings: Settings, user: User, target_type: str, target_id: int, reason: str
) -> ContentReportResult:
    if reason not in REPORT_REASONS:
        raise ServiceError("invalid")
    obj = await _content_target(session, target_type, target_id)
    if obj.author_id == user.id:
        raise ServiceError("own_content")
    duplicate = await session.scalar(
        select(Report.id).where(
            Report.reporter_id == user.id, Report.target_type == target_type, Report.target_id == target_id
        )
    )
    if duplicate is not None:
        return ContentReportResult("duplicate")
    report = Report(
        reporter_id=user.id,
        reported_id=obj.author_id,
        target_type=target_type,
        target_id=target_id,
        reason=reason,
    )
    session.add(report)
    await session.flush()
    reporters = await session.scalar(
        select(func.count(func.distinct(Report.reporter_id))).where(
            Report.target_type == target_type, Report.target_id == target_id, Report.status == REPORT_OPEN
        )
    )
    hidden = False
    if int(reporters or 0) >= settings.content_auto_hide_reports:
        await _hide(session, target_type, obj)
        hidden = True
        logger.info("%s id=%s auto-hidden after %s reports", target_type, target_id, reporters)
    await session.commit()
    return ContentReportResult("created", report, hidden)


async def _hide(session: AsyncSession, target_type: str, obj) -> None:
    if target_type == TARGET_COMMENT:
        if obj.status == COMMENT_VISIBLE:
            obj.status = COMMENT_HIDDEN
            await session.execute(
                update(Post).where(Post.id == obj.post_id).values(comments_count=Post.comments_count - 1)
            )
    else:
        obj.status = STATUS_HIDDEN


async def get_report_target(session: AsyncSession, report: Report):
    model = {TARGET_POST: Post, TARGET_COMMENT: PostComment, TARGET_POLL: Poll}.get(report.target_type)
    if model is None or report.target_id is None:
        return None
    return await session.get(model, report.target_id)


async def resolve_content_reports(
    session: AsyncSession, report: Report, action: str, admin_telegram_id: int
) -> None:
    """action: 'remove' (delete content) or 'dismiss' (restore if it was hidden).

    Closes every open report about the same target. Caller commits.
    """
    target = await get_report_target(session, report)
    if action == "remove" and target is not None:
        if report.target_type == TARGET_COMMENT:
            if target.status == COMMENT_VISIBLE:
                await session.execute(
                    update(Post).where(Post.id == target.post_id).values(comments_count=Post.comments_count - 1)
                )
            target.status = COMMENT_DELETED
        else:
            target.status = STATUS_DELETED
    elif action == "dismiss" and target is not None:
        if report.target_type == TARGET_COMMENT and target.status == COMMENT_HIDDEN:
            target.status = COMMENT_VISIBLE
            await session.execute(
                update(Post).where(Post.id == target.post_id).values(comments_count=Post.comments_count + 1)
            )
        elif report.target_type != TARGET_COMMENT and target.status == STATUS_HIDDEN:
            target.status = STATUS_APPROVED
    now = utcnow()
    await session.execute(
        update(Report)
        .where(
            Report.target_type == report.target_type,
            Report.target_id == report.target_id,
            Report.status == REPORT_OPEN,
        )
        .values(
            status=REPORT_DISMISSED if action == "dismiss" else REPORT_RESOLVED,
            resolved_at=now,
            resolved_by=admin_telegram_id,
            resolution=action,
        )
    )


# --------------------------------------------------------------- moderation

async def pending_queue(session: AsyncSession, limit: int = 30) -> tuple[list[Post], list[PollView]]:
    posts = list(
        (
            await session.execute(
                select(Post).where(Post.status == STATUS_PENDING).order_by(Post.created_at).limit(limit)
            )
        ).scalars()
    )
    polls = list(
        (
            await session.execute(
                select(Poll).where(Poll.status == STATUS_PENDING).order_by(Poll.created_at).limit(limit)
            )
        ).scalars()
    )
    options = await _options(session, [p.id for p in polls])
    return posts, [PollView(p, options.get(p.id, []), None, False) for p in polls]


async def count_pending(session: AsyncSession) -> int:
    posts = await session.scalar(select(func.count(Post.id)).where(Post.status == STATUS_PENDING))
    polls = await session.scalar(select(func.count(Poll.id)).where(Poll.status == STATUS_PENDING))
    return int(posts or 0) + int(polls or 0)


async def moderate(
    session: AsyncSession, target: str, target_id: int, approve: bool, admin_telegram_id: int, reason: str = ""
) -> Post | Poll | None:
    """Approve or reject a pending post / poll. Returns None if it is no longer pending."""
    model = {"post": Post, "poll": Poll}.get(target)
    if model is None:
        raise ServiceError("invalid")
    obj = await session.get(model, target_id)
    if obj is None or obj.status != STATUS_PENDING:
        return None
    now = utcnow()
    obj.moderated_by = admin_telegram_id
    if approve:
        obj.status = STATUS_APPROVED
        if isinstance(obj, Poll) and obj.closes_at is not None:
            # closes_at holds the requested duration counted from submission; restart it now.
            obj.closes_at = now + (obj.closes_at - obj.created_at)
        obj.published_at = now
    else:
        obj.status = STATUS_REJECTED
        if isinstance(obj, Post):
            obj.reject_reason = reason[:255] or None
    report_repo.add_admin_log(
        session,
        admin_telegram_id,
        f"{target}_{'approve' if approve else 'reject'}",
        obj.author_id,
        f"{target} #{obj.id}",
    )
    await session.commit()
    return obj
