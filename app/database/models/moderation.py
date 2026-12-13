from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, BigIntPK, UTCDateTime, utcnow

REPORT_OPEN = "open"
REPORT_RESOLVED = "resolved"
REPORT_DISMISSED = "dismissed"

TARGET_CHAT_PARTNER = "chat_partner"
TARGET_POST = "post"
TARGET_COMMENT = "comment"
TARGET_POLL = "poll"
TARGET_PROFILE = "dating_profile"
CONTENT_TARGETS = (TARGET_POST, TARGET_COMMENT, TARGET_POLL, TARGET_PROFILE)

REPORT_REASONS = ("spam", "abuse", "sexual", "personal_data", "threat", "other")


class Report(Base):
    """A complaint about a user (Phase 1) or content (later phases).

    `target_type` + `target_id` make the table reusable for confessions,
    comments and community posts without schema changes.
    """

    __tablename__ = "reports"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    reporter_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    reported_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    match_id: Mapped[int | None] = mapped_column(
        ForeignKey("anonymous_matches.id", ondelete="SET NULL")
    )
    target_type: Mapped[str] = mapped_column(String(32), default=TARGET_CHAT_PARTNER)
    target_id: Mapped[int | None] = mapped_column(BigInteger)
    reason: Mapped[str] = mapped_column(String(32))
    comment: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default=REPORT_OPEN)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, index=True)
    resolved_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    resolved_by: Mapped[int | None] = mapped_column(BigInteger)  # admin telegram id
    resolution: Mapped[str | None] = mapped_column(String(64))

    __table_args__ = (
        UniqueConstraint("reporter_id", "match_id", name="uq_reports_reporter_match"),
        Index("ix_reports_status_created", "status", "created_at"),
    )


class AdminLog(Base):
    """Audit trail of every moderation action."""

    __tablename__ = "admin_logs"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    admin_telegram_id: Mapped[int] = mapped_column(BigInteger, index=True)
    action: Mapped[str] = mapped_column(String(32))
    target_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    details: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, index=True)
