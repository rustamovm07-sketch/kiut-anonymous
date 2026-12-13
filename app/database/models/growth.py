"""v8 growth features: chat streaks, invite milestones, the bot in group chats,
inline polls and the auto-posting channel."""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import BigInteger, Boolean, Date, ForeignKey, Index, Integer, String, Text, UniqueConstraint, false, true
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, BigIntPK, UTCDateTime, utcnow

CHANNEL_POSTED = "posted"
CHANNEL_SKIPPED = "skipped"


class ChatStreak(Base):
    """Two people who write to each other every (Tashkent) day keep a 🔥 streak.

    One row per pair (`user_low_id` < `user_high_id`). `day` is the day being
    filled in (who already wrote that day); `last_day` is the last day both wrote.
    """

    __tablename__ = "chat_streaks"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    user_low_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    user_high_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    streak: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    best: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    last_day: Mapped[date | None] = mapped_column(Date, index=True)
    day: Mapped[date | None] = mapped_column(Date)
    low_wrote: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    high_wrote: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    reminded_day: Mapped[date | None] = mapped_column(Date)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)

    __table_args__ = (UniqueConstraint("user_low_id", "user_high_id"),)


class ReferralReward(Base):
    """A Premium gift for reaching an invite milestone (1, 3, 5, 10 friends...). Once per level."""

    __tablename__ = "referral_rewards"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    level: Mapped[int] = mapped_column(Integer)
    days: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    __table_args__ = (UniqueConstraint("user_id", "level"),)


class BotGroup(Base):
    """A Telegram group the bot was added to. `token` goes into deep links (never the chat id)."""

    __tablename__ = "bot_groups"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    chat_id: Mapped[int] = mapped_column(BigInteger, unique=True)
    token: Mapped[str] = mapped_column(String(16), unique=True)
    title: Mapped[str] = mapped_column(String(128), default="", server_default="")
    language: Mapped[str] = mapped_column(String(2), default="uz", server_default="uz")
    anon_enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    added_by_tg: Mapped[int | None] = mapped_column(BigInteger)
    anon_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)


class GroupAnonMessage(Base):
    """An anonymous message posted to a group through the bot.

    The author is kept (staff only) so abuse can be traced, like everywhere else in the app."""

    __tablename__ = "group_anon_messages"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    group_id: Mapped[int] = mapped_column(ForeignKey("bot_groups.id", ondelete="CASCADE"))
    author_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    text: Mapped[str] = mapped_column(Text)
    message_id: Mapped[int | None] = mapped_column(BigInteger)
    reports: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    reporters: Mapped[str] = mapped_column(Text, default="", server_default="")  # comma separated Telegram ids
    hidden: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    __table_args__ = (
        Index("ix_group_anon_group_created", "group_id", "created_at"),
        Index("ix_group_anon_author_created", "author_id", "created_at"),
    )


class InlinePoll(Base):
    """An anonymous poll sent with inline mode (@bot in any chat) or /poll in a group.

    Votes are kept per Telegram account so nobody votes twice; only totals are shown."""

    __tablename__ = "inline_polls"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    token: Mapped[str] = mapped_column(String(16), unique=True)
    creator_tg: Mapped[int] = mapped_column(BigInteger, index=True)
    question: Mapped[str] = mapped_column(String(256))
    options: Mapped[str] = mapped_column(Text)  # JSON list of option texts
    counts: Mapped[str] = mapped_column(Text, default="[]", server_default="[]")  # JSON list of ints
    language: Mapped[str] = mapped_column(String(2), default="uz", server_default="uz")
    total: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, index=True)
    last_vote_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class InlinePollVote(Base):
    __tablename__ = "inline_poll_votes"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    poll_id: Mapped[int] = mapped_column(ForeignKey("inline_polls.id", ondelete="CASCADE"))
    voter_tg: Mapped[int] = mapped_column(BigInteger)
    option: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    __table_args__ = (UniqueConstraint("poll_id", "voter_tg"),)


class ChannelPost(Base):
    """A post that went to the public channel (or that staff chose to skip)."""

    __tablename__ = "channel_posts"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    post_id: Mapped[int] = mapped_column(ForeignKey("posts.id", ondelete="CASCADE"), unique=True)
    status: Mapped[str] = mapped_column(String(16), default=CHANNEL_POSTED)
    message_id: Mapped[int | None] = mapped_column(BigInteger)
    by_staff: Mapped[int | None] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, index=True)
