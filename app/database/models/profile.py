"""Open chat profiles, friends, chat ratings and daily usage counters."""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import Boolean, Date, ForeignKey, Index, Integer, SmallInteger, String, UniqueConstraint, false, true
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, BigIntPK, UTCDateTime, utcnow


class UserProfile(Base):
    """What chat partners see: nickname, avatar, course, faculty, interests, bio.

    Everything is optional and chosen by the user; the Telegram account is shown
    only after both people agree to exchange contacts.
    """

    __tablename__ = "user_profiles"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    nickname: Mapped[str] = mapped_column(String(24), default="")
    avatar: Mapped[str] = mapped_column(String(16), default="mask")
    color: Mapped[str] = mapped_column(String(16), default="violet")
    gender: Mapped[str | None] = mapped_column(String(1))  # "m" | "f" | None
    course: Mapped[int | None] = mapped_column(SmallInteger)  # 1..6
    faculty: Mapped[str | None] = mapped_column(String(32))
    bio: Mapped[str] = mapped_column(String(160), default="")
    interests: Mapped[str] = mapped_column(String(200), default="")  # comma separated codes
    visible_online: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    notify_searches: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    incognito: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())  # Premium
    rating_up: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    rating_down: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # v5 "luxury" profile
    mood: Mapped[str | None] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(40), default="", server_default="")
    looking_for: Mapped[str] = mapped_column(String(60), default="", server_default="")  # comma separated
    cover: Mapped[str] = mapped_column(String(16), default="classic", server_default="classic")
    frame: Mapped[str] = mapped_column(String(16), default="none", server_default="none")  # Premium
    name_glow: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())  # Premium
    boost_until: Mapped[datetime | None] = mapped_column(UTCDateTime)
    views: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # v6: profile photo (file name under MEDIA_DIR/photos) and "people who are not searching
    # may still start a chat with me" (search finds everyone who joined the bot).
    photo: Mapped[str | None] = mapped_column(String(64))
    open_chats: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)


class FriendLike(Base):
    """`from_id` wants to be friends with `to_id`. Two rows in both directions = friends."""

    __tablename__ = "friend_likes"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    from_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    to_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    __table_args__ = (UniqueConstraint("from_id", "to_id"),)


class ChatRating(Base):
    """One thumbs up / down per person per finished chat."""

    __tablename__ = "chat_ratings"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    match_id: Mapped[int] = mapped_column(ForeignKey("anonymous_matches.id", ondelete="CASCADE"))
    rater_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    rated_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    value: Mapped[int] = mapped_column(SmallInteger)  # +1 / -1
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    __table_args__ = (UniqueConstraint("match_id", "rater_id"),)


class DailyUsage(Base):
    """Per-day counters for free-plan limits (Tashkent date)."""

    __tablename__ = "daily_usage"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    day: Mapped[date] = mapped_column(Date)
    searches: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    invites: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    spins: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # v7: free plan searches are limited per clock hour (Tashkent), e.g. "2026-12-07T14".
    search_hour: Mapped[str | None] = mapped_column(String(13))
    hour_searches: Mapped[int] = mapped_column(Integer, default=0, server_default="0")

    __table_args__ = (UniqueConstraint("user_id", "day"), Index("ix_daily_usage_day", "day"))


class ProfileView(Base):
    """`viewer_id` opened `viewed_id`'s profile on `day` (one row per pair per day)."""

    __tablename__ = "profile_views"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    viewer_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    viewed_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    day: Mapped[date] = mapped_column(Date)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    __table_args__ = (
        UniqueConstraint("viewer_id", "viewed_id", "day"),
        Index("ix_profile_views_viewed", "viewed_id", "created_at"),
    )


class Gift(Base):
    """A virtual gift bought with points. `from_id` is hidden from the receiver when `anonymous`."""

    __tablename__ = "gifts"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    from_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    to_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    gift: Mapped[str] = mapped_column(String(16))
    anonymous: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class Story(Base):
    """A photo story that disappears after 24 hours (v6)."""

    __tablename__ = "stories"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    file: Mapped[str] = mapped_column(String(64))
    caption: Mapped[str] = mapped_column(String(200), default="", server_default="")
    views: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    likes: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    reports: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    hidden: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime, index=True)

    __table_args__ = (Index("ix_stories_user_expires", "user_id", "expires_at"),)


class StoryView(Base):
    """`viewer_id` saw a story (and maybe liked or reported it). One row per viewer per story."""

    __tablename__ = "story_views"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    story_id: Mapped[int] = mapped_column(ForeignKey("stories.id", ondelete="CASCADE"))
    viewer_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    liked: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    reported: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    __table_args__ = (UniqueConstraint("story_id", "viewer_id"), Index("ix_story_views_story", "story_id", "created_at"))


class WelcomeGrant(Base):
    """One welcome Premium per Telegram account, even after the account data is deleted.

    Only a keyed hash of the Telegram id is kept (no way back to the person)."""

    __tablename__ = "welcome_grants"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    key: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class PersonNote(Base):
    """A private note about another person, seen only by its owner (Premium)."""

    __tablename__ = "person_notes"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    person_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    text: Mapped[str] = mapped_column(String(200), default="")
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)

    __table_args__ = (UniqueConstraint("owner_id", "person_id"),)
