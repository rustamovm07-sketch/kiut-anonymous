"""Confessions, community, questions, comments, polls, content reports, ads."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.text import tashkent_day_start
from app.database.base import utcnow
from app.database.models import Post, PostComment, User
from app.services import admin_service, content_service
from app.services.content_service import PollView
from app.webapp.api.deps import Deps, iso


class PostIn(BaseModel):
    kind: str
    text: str
    section: str | None = None


class CommentIn(BaseModel):
    text: str
    reply_to: int | None = None  # v9: answer to a comment


class PollIn(BaseModel):
    question: str
    options: list[str]
    days: int = 0


class VoteIn(BaseModel):
    option_id: int


class ReportIn(BaseModel):
    target_type: str
    target_id: int
    reason: str


def post_card(post: Post, viewer: User, liked: bool = False) -> dict:
    return {
        "id": post.id,
        "kind": post.kind,
        "section": post.section,
        "text": post.text,
        "status": post.status,
        "likes": post.likes_count,
        "comments": post.comments_count,
        "liked": liked,
        "mine": post.author_id == viewer.id,
        "created": iso(post.created_at),
        "published": iso(post.published_at),
        "reject_reason": post.reject_reason if post.author_id == viewer.id else None,
        "pinned": post.pinned_at is not None and post.status == "approved",
    }


def comment_card(comment: PostComment, viewer: User, post_author_id: int | None) -> dict:
    return {
        "id": comment.id,
        "text": comment.text,
        "mine": comment.author_id == viewer.id,
        # "Author" badge without revealing who it is.
        "by_author": comment.author_id is not None and comment.author_id == post_author_id,
        "created": iso(comment.created_at),
        "reply_to": comment.reply_to_id,  # v9: the app quotes that comment (or "deleted")
    }


def poll_card(view: PollView) -> dict:
    poll = view.poll
    is_open = content_service.poll_is_open(poll)
    show_results = view.voted_option is not None or not is_open or view.mine
    return {
        "id": poll.id,
        "question": poll.question,
        "status": poll.status,
        "open": is_open,
        "closes": iso(poll.closes_at),
        "total": poll.total_votes if show_results else None,
        "voted": view.voted_option,
        "mine": view.mine,
        "created": iso(poll.created_at),
        "options": [
            {"id": o.id, "text": o.text, "votes": o.votes_count if show_results else None} for o in view.options
        ],
    }


def build(deps: Deps) -> APIRouter:
    router = APIRouter(prefix="/api")
    settings = deps.settings
    notifier = deps.notifier

    @router.get("/trending")
    async def trending(user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        items = await content_service.trending(session, user)
        return {"items": [post_card(p, user, liked) for p, liked in items]}

    @router.get("/pulse")
    async def pulse(user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        data = await content_service.pulse(session, tashkent_day_start(utcnow()))
        return {**data, "online": deps.hub.online_count()}

    @router.get("/announcement")
    async def announcement(user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        return {"announcement": await admin_service.public_announcement(session, user.language or "uz")}

    @router.get("/feed")
    async def feed(
        kind: str,
        section: str | None = None,
        offset: int = 0,
        sort: str = content_service.SORT_NEW,
        user: User = Depends(deps.member),
        session: AsyncSession = Depends(deps.session),
    ):
        items = await content_service.feed(session, user, kind, section, offset, sort=sort)
        ad = None
        if offset == 0 and not user.has_premium():
            picked = await admin_service.pick_ad(session)
            if picked is not None:
                ad = {"id": picked.id, "title": picked.title, "text": picked.text, "has_url": bool(picked.url)}
        return {"items": [post_card(p, user, liked) for p, liked in items], "ad": ad, "page": content_service.PAGE_SIZE}

    @router.post("/posts")
    async def create_post(body: PostIn, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        post = await content_service.create_post(session, settings, user, body.kind, body.text, body.section)
        if post.status == "pending":  # v8: staff are asked only when posts wait for approval
            notifier.new_post(post)
        return {"post": post_card(post, user), "published": post.status == "approved"}

    @router.get("/posts/{post_id}")
    async def get_post(post_id: int, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        post, liked, comments = await content_service.post_detail(session, user, post_id)
        return {
            "post": post_card(post, user, liked),
            "comments": [comment_card(c, user, post.author_id) for c in comments],
        }

    @router.post("/posts/{post_id}/like")
    async def like(post_id: int, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        liked, count = await content_service.toggle_like(session, user, post_id)
        return {"liked": liked, "likes": count}

    @router.post("/posts/{post_id}/comments")
    async def comment(
        post_id: int, body: CommentIn, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)
    ):
        created, post = await content_service.add_comment(session, user, post_id, body.text, body.reply_to)
        if post.author_id is not None and post.author_id != user.id:
            key = "notify_answer" if post.kind == "question" else "notify_comment"
            notifier.user(post.author_id, key, kind="comments")
        if created.reply_to_id is not None:
            # v9: the person whose comment was answered hears about it (once; the post author
            # already got the message above).
            target = await session.get(PostComment, created.reply_to_id)
            if target is not None and target.author_id not in (None, user.id, post.author_id):
                notifier.user(target.author_id, "notify_comment_reply", kind="comments")
        return {"comment": comment_card(created, user, post.author_id), "comments": post.comments_count}

    @router.delete("/posts/{post_id}")
    async def delete_post(post_id: int, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        await content_service.delete_own_post(session, user, post_id)
        return {"ok": True}

    @router.delete("/comments/{comment_id}")
    async def delete_comment(
        comment_id: int, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)
    ):
        await content_service.delete_own_comment(session, user, comment_id)
        return {"ok": True}

    @router.get("/my/content")
    async def my_content(user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        posts = await content_service.my_posts(session, user)
        polls = await content_service.my_polls(session, user)
        return {"posts": [post_card(p, user) for p in posts], "polls": [poll_card(v) for v in polls]}

    @router.get("/polls")
    async def polls(offset: int = 0, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        views = await content_service.list_polls(session, user, offset)
        return {"items": [poll_card(v) for v in views], "page": content_service.PAGE_SIZE}

    @router.post("/polls")
    async def create_poll(body: PollIn, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        poll = await content_service.create_poll(session, settings, user, body.question, body.options, body.days)
        if poll.status == "pending":  # v8: staff are asked only when posts wait for approval
            notifier.new_poll(poll)
        return {"ok": True, "id": poll.id, "published": poll.status == "approved"}

    @router.post("/polls/{poll_id}/vote")
    async def vote(
        poll_id: int, body: VoteIn, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)
    ):
        view = await content_service.vote(session, user, poll_id, body.option_id)
        return {"poll": poll_card(view)}

    @router.delete("/polls/{poll_id}")
    async def delete_poll(poll_id: int, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        await content_service.delete_own_poll(session, user, poll_id)
        return {"ok": True}

    @router.post("/report")
    async def report(body: ReportIn, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        result = await content_service.report_content(
            session, settings, user, body.target_type, body.target_id, body.reason
        )
        return {"status": result.status, "hidden": result.hidden}

    @router.post("/ads/{ad_id}/click")
    async def ad_click(ad_id: int, user: User = Depends(deps.member), session: AsyncSession = Depends(deps.session)):
        url = await admin_service.click_ad(session, ad_id)
        if url is None:
            raise HTTPException(status_code=404, detail="not_found")
        return {"url": url}

    return router
