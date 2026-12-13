"""Dating, referrals, daily rewards and per-user settings."""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import Boolean, CheckConstraint, Date, ForeignKey, Index, Integer, String, Text, UniqueConstraint, false, true
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, BigIntPK, UTCDateTime, utcnow

DATING_MIN_AGE = 18
DATING_MAX_AGE = 60

REFERRAL_PENDING = "pending"
REFERRAL_QUALIFIED = "qualified"


class DatingProfile(Base):
    __tablename__ = "dating_profiles"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True)
    nickname: Mapped[str] = mapped_column(String(32))
    age: Mapped[int] = mapped_column(Integer)
    faculty: Mapped[str | None] = mapped_column(String(64))
    interests: Mapped[str] = mapped_column(String(200), default="")
    bio: Mapped[str] = mapped_column(String(300), default="")
    is_hidden: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    age_confirmed_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)

    __table_args__ = (
        CheckConstraint(f"age >= {DATING_MIN_AGE} AND age <= {DATING_MAX_AGE}", name="age_range"),
    )


class DatingLike(Base):
    """One row per (from, to). liked=False means "pass" (not shown again)."""

    __tablename__ = "dating_likes"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    from_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    to_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    liked: Mapped[bool] = mapped_column(Boolean)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    __table_args__ = (
        UniqueConstraint("from_id", "to_id"),
        Index("ix_dating_likes_to_liked", "to_id", "liked"),
    )


class Referral(Base):
    __tablename__ = "referrals"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    referrer_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    referred_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True)
    status: Mapped[str] = mapped_column(String(16), default=REFERRAL_PENDING)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    qualified_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class DailyReward(Base):
    __tablename__ = "daily_rewards"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    reward_date: Mapped[date] = mapped_column(Date)
    streak: Mapped[int] = mapped_column(Integer)
    points: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    __table_args__ = (UniqueConstraint("user_id", "reward_date"),)


class UserSettings(Base):
    __tablename__ = "user_settings"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    notify_comments: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    notify_matches: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    notify_system: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    # Premium chat privacy (honoured only while the user has Premium; checked at use time).
    hide_read: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    hide_typing: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    same_language: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    show_premium_badge: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    # v10: app design. "minimal" (light on the phone) for everyone; Premium may pick another one.
    # Staff can lock a person to "minimal" (design_locked) - e.g. for a slow phone.
    design: Mapped[str] = mapped_column(String(16), default="minimal", server_default="minimal")
    design_locked: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())


class AppConfig(Base):
    """Small key -> JSON settings edited from the admin panel (e.g. the home announcement)."""

    __tablename__ = "app_config"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)
