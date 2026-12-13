from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import BigInteger, Boolean, Date, ForeignKey, Integer, String, false
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, BigIntPK, UTCDateTime, utcnow


class User(Base):
    """A bot user.

    `id` is the internal id used everywhere (matches, reports, admin tools).
    `telegram_id` is only used to deliver messages and is never shown to
    other users.
    """

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    telegram_id: Mapped[int] = mapped_column(BigInteger, unique=True, index=True)
    username: Mapped[str | None] = mapped_column(String(64))
    language: Mapped[str | None] = mapped_column(String(2))
    # v7: public Telegram account data (refreshed on every /start and app open). Shown only to admins.
    tg_first_name: Mapped[str | None] = mapped_column(String(64))
    tg_last_name: Mapped[str | None] = mapped_column(String(64))
    tg_language: Mapped[str | None] = mapped_column(String(8))
    tg_premium: Mapped[bool | None] = mapped_column(Boolean)

    referral_code: Mapped[str] = mapped_column(String(16), unique=True)
    referred_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )

    terms_accepted_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    is_premium: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    premium_until: Mapped[datetime | None] = mapped_column(UTCDateTime)
    # v17: which paid plan the paid time is (app.core.plans.TIERS); NULL = Premium (before v17).
    tier: Mapped[str | None] = mapped_column(String(16))
    # v17 shop extras bought with Stars: spotlight boosts and lucky spins on top of the daily ones.
    boost_credits: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    spin_credits: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # v6: when the "Premium ends soon / ended" bot message was last sent (one per period).
    premium_notice_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    is_banned: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    ban_until: Mapped[datetime | None] = mapped_column(UTCDateTime)  # NULL + is_banned = permanent
    ban_reason: Mapped[str | None] = mapped_column(String(255))

    # User blocked the bot in Telegram -> do not match / message them.
    bot_blocked: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())

    # "user" | "moderator" | "admin". ADMIN_IDS from .env are always admins.
    role: Mapped[str] = mapped_column(String(16), default="user", server_default="user")
    points: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    streak: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    last_reward_date: Mapped[date | None] = mapped_column(Date)

    chats_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    messages_sent: Mapped[int] = mapped_column(Integer, default=0, server_default="0")

    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)
    last_active_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, index=True)

    @property
    def is_registered(self) -> bool:
        return self.language is not None and self.terms_accepted_at is not None

    def is_banned_now(self, now: datetime | None = None) -> bool:
        if not self.is_banned:
            return False
        if self.ban_until is None:
            return True
        return self.ban_until > (now or utcnow())

    def has_premium(self, now: datetime | None = None) -> bool:
        if not self.is_premium:
            return False
        return self.premium_until is None or self.premium_until > (now or utcnow())
