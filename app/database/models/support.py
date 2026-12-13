"""v7: messages to the KIUT Anonymous team (complaints, suggestions, questions, appeals)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, BigIntPK, UTCDateTime, utcnow

TICKET_OPEN = "open"
TICKET_ANSWERED = "answered"
TICKET_CLOSED = "closed"
TICKET_STATUSES = (TICKET_OPEN, TICKET_ANSWERED, TICKET_CLOSED)
# complaint | suggestion | question | bug | appeal (ban) | other
TICKET_KINDS = ("complaint", "suggestion", "question", "bug", "appeal", "other")


class SupportTicket(Base):
    """One message from a user to the team. Staff answer it; the bot delivers the answer."""

    __tablename__ = "support_tickets"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(16), default="other")
    text: Mapped[str] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(8), default="app")  # app | bot
    status: Mapped[str] = mapped_column(String(12), default=TICKET_OPEN)
    answer: Mapped[str | None] = mapped_column(Text)
    answered_by: Mapped[int | None] = mapped_column(BigInteger)  # staff Telegram ID (never shown to users)
    answered_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)

    __table_args__ = (Index("ix_support_tickets_status_created", "status", "created_at"),)
