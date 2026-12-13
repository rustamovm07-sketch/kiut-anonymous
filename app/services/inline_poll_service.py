"""v8 anonymous polls that live in any Telegram chat (inline mode or /poll in a group).

`@bot Savol? | Variant 1 | Variant 2` in any chat sends a poll message whose buttons
are handled by the bot. Who voted for what is never shown - only the totals.
One vote per Telegram account; tapping another option changes the vote.
"""

from __future__ import annotations

import hashlib
import html
import json
from datetime import datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.base import utcnow
from app.database.models import InlinePoll, InlinePollVote
from app.localization import t

MIN_OPTIONS, MAX_OPTIONS = 2, 6
QUESTION_MIN, QUESTION_MAX = 3, 200
OPTION_MAX = 40
SEPARATORS = ("|", ";", "\n")
DRAFT_TTL = timedelta(days=1)  # polls nobody voted in are removed after a day
BAR = 10


def parse(text: str) -> tuple[str, list[str]] | None:
    """"Question? | A | B" -> ("Question?", ["A", "B"]). None if it is not a full poll."""
    text = (text or "").strip()
    for sep in SEPARATORS:
        if sep in text:
            parts = [" ".join(p.split()) for p in text.split(sep)]
            break
    else:
        return None
    parts = [p for p in parts if p]
    if len(parts) < 1 + MIN_OPTIONS:
        return None
    question = parts[0][:QUESTION_MAX]
    options: list[str] = []
    for part in parts[1:]:
        part = part[:OPTION_MAX]
        if part.lower() not in {o.lower() for o in options}:
            options.append(part)
        if len(options) == MAX_OPTIONS:
            break
    if len(question) < QUESTION_MIN or len(options) < MIN_OPTIONS:
        return None
    return question, options


def default_options(lang: str) -> list[str]:
    return [t(lang, "poll_yes"), t(lang, "poll_no"), t(lang, "poll_maybe")]


def question_only(text: str) -> str | None:
    text = " ".join((text or "").split())[:QUESTION_MAX]
    return text if len(text) >= QUESTION_MIN else None


def _token(creator_tg: int, question: str, options: list[str]) -> str:
    raw = json.dumps([creator_tg, question, options], ensure_ascii=False)
    return hashlib.sha256(raw.encode()).hexdigest()[:12]


def options_of(poll: InlinePoll) -> list[str]:
    try:
        value = json.loads(poll.options)
    except ValueError:
        return []
    return [str(v) for v in value] if isinstance(value, list) else []


def counts_of(poll: InlinePoll) -> list[int]:
    try:
        value = json.loads(poll.counts or "[]")
    except ValueError:
        value = []
    n = len(options_of(poll))
    value = [int(v) for v in value if isinstance(v, int)] if isinstance(value, list) else []
    return (value + [0] * n)[:n]


async def draft(session: AsyncSession, creator_tg: int, lang: str, question: str, options: list[str]) -> InlinePoll:
    """The same text from the same person gives the same poll (inline queries repeat while typing)."""
    token = _token(creator_tg, question, options)
    poll = await get(session, token)
    if poll is not None:
        return poll
    poll = InlinePoll(token=token, creator_tg=creator_tg, question=question,
                      options=json.dumps(options, ensure_ascii=False), counts=json.dumps([0] * len(options)),
                      language=lang, total=0)
    session.add(poll)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        existing = await get(session, token)
        if existing is None:
            raise
        return existing
    return poll


async def get(session: AsyncSession, token: str) -> InlinePoll | None:
    return await session.scalar(select(InlinePoll).where(InlinePoll.token == token))


VOTE_NEW, VOTE_CHANGED, VOTE_SAME = "new", "changed", "same"


async def vote(session: AsyncSession, poll: InlinePoll, voter_tg: int, option: int) -> str | None:
    """-> new | changed | same, or None for an option that does not exist."""
    counts = counts_of(poll)
    if not 0 <= option < len(counts):
        return None
    row = await session.scalar(
        select(InlinePollVote).where(InlinePollVote.poll_id == poll.id, InlinePollVote.voter_tg == voter_tg)
    )
    if row is not None and row.option == option:
        return VOTE_SAME
    if row is None:
        session.add(InlinePollVote(poll_id=poll.id, voter_tg=voter_tg, option=option))
        counts[option] += 1
        poll.total = (poll.total or 0) + 1
        status = VOTE_NEW
    else:
        if 0 <= row.option < len(counts):
            counts[row.option] = max(0, counts[row.option] - 1)
        counts[option] += 1
        row.option = option
        status = VOTE_CHANGED
    poll.counts = json.dumps(counts)
    poll.last_vote_at = utcnow()
    try:
        await session.commit()
    except IntegrityError:  # double tap
        await session.rollback()
        await session.refresh(poll)
        return VOTE_SAME
    return status


def render(poll: InlinePoll) -> str:
    """The poll message (HTML): question, a bar per option, total votes."""
    lang = poll.language
    options = options_of(poll)
    counts = counts_of(poll)
    total = sum(counts)
    lines = [f"📊 <b>{html.escape(poll.question)}</b>", ""]
    for text, n in zip(options, counts):
        pct = round(n * 100 / total) if total else 0
        filled = round(n * BAR / total) if total else 0
        lines.append(f"{html.escape(text)}")
        lines.append(f"{'▰' * filled}{'▱' * (BAR - filled)} <b>{pct}%</b> · {n}")
    lines.append("")
    lines.append(t(lang, "poll_footer", n=total))
    return "\n".join(lines)


async def cleanup(session: AsyncSession, now: datetime | None = None) -> int:
    """Drafts (inline queries typed but never voted in) older than a day."""
    cutoff = (now or utcnow()) - DRAFT_TTL
    result = await session.execute(delete(InlinePoll).where(InlinePoll.total == 0, InlinePoll.created_at < cutoff))
    await session.commit()
    return int(result.rowcount or 0)


async def stats(session: AsyncSession) -> dict:
    from sqlalchemy import func

    polls = await session.scalar(select(func.count(InlinePoll.id)).where(InlinePoll.total > 0))
    votes = await session.scalar(select(func.count(InlinePollVote.id)))
    return {"polls": int(polls or 0), "votes": int(votes or 0)}
