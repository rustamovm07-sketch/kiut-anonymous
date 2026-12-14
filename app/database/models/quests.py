"""v23 bonus quests: "subscribe to our channel", "follow us on Instagram", "post a story" ...

The admin creates a quest with its reward (points / Premium days / a gift). A student does it and:
- "auto": a Telegram channel / group - the bot checks the membership itself (the bot must be an
  admin there);
- "proof": a screenshot (Instagram follow, a story) that an admin approves or rejects;
- "click": opening the link is enough (no check possible, small rewards only).
Every student gets each reward once. A daily bot reminder lists the quests not done yet
(only to people who still have some, respecting their notification switch, with a "mute" button).
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, BigIntPK, UTCDateTime, utcnow

QUEST_KINDS = ("telegram", "instagram", "story", "link", "other")
QUEST_VERIFY = ("auto", "proof", "click")
CLAIM_PENDING, CLAIM_APPROVED, CLAIM_REJECTED = "pending", "approved", "rejected"
SOURCE_QUEST = "quest"


class Quest(Base):
    __tablename__ = "quests"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    kind: Mapped[str] = mapped_column(String(12))
    verify: Mapped[str] = mapped_column(String(8))
    title: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(Text, default="")
    url: Mapped[str] = mapped_column(String(300), default="")  # the page to open (channel / profile ...)
    chat: Mapped[str] = mapped_column(String(64), default="")  # "auto": @channel or -100... id
    reward_points: Mapped[int] = mapped_column(Integer, default=0)
    reward_premium_days: Mapped[int] = mapped_column(Integer, default=0)
    reward_gift: Mapped[str] = mapped_column(String(16), default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    sort: Mapped[int] = mapped_column(Integer, default=0)
    ends_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    created_by: Mapped[int | None] = mapped_column(Integer)  # admin's Telegram id (log only)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class QuestClaim(Base):
    __tablename__ = "quest_claims"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    quest_id: Mapped[int] = mapped_column(ForeignKey("quests.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(10), default=CLAIM_PENDING)
    proof: Mapped[str | None] = mapped_column(String(64))  # screenshot file (media/proofs), removed after review
    note: Mapped[str] = mapped_column(String(300), default="")  # the reason of a rejection
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    reviewed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    reviewed_by: Mapped[int | None] = mapped_column(Integer)  # admin's Telegram id

    __table_args__ = (UniqueConstraint("quest_id", "user_id", name="uq_quest_claim"),)


class QuestReminder(Base):
    """The daily reminder: the last day it was sent and the person's own "do not remind me"."""

    __tablename__ = "quest_reminders"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    last_day: Mapped[str | None] = mapped_column(String(10))
    muted: Mapped[bool] = mapped_column(Boolean, default=False)
