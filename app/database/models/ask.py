"""v24.1 "Anonymous questions" (an NGL-style inbox): every student gets a personal link
t.me/<bot>?start=q_<token>. Whoever opens it writes an anonymous question in the bot; the owner
gets it in the bot and in the app and may answer (the answer goes back to the writer, still
anonymous), hide it, block the writer or report it. People share the link in their stories, so
every new writer is invited to get their own link - and a new person who joined through a link
counts as the owner's invited friend (the usual referral reward).

The writer is anonymous for the owner; the system keeps `sender_id` only for blocking and for
moderation of reported messages (said in the rules).
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, BigIntPK, UTCDateTime, utcnow

ASK_NEW, ASK_READ, ASK_ANSWERED, ASK_HIDDEN = "new", "read", "answered", "hidden"


class AskLink(Base):
    __tablename__ = "ask_links"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    token: Mapped[str] = mapped_column(String(16), unique=True, index=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    received: Mapped[int] = mapped_column(Integer, default=0)
    joined: Mapped[int] = mapped_column(Integer, default=0)  # new people who came to the bot through the link
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class AskMessage(Base):
    __tablename__ = "ask_messages"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    sender_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    text: Mapped[str] = mapped_column(String(500))
    answer: Mapped[str] = mapped_column(String(500), default="")
    status: Mapped[str] = mapped_column(String(10), default=ASK_NEW, index=True)
    reported: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, index=True)
    answered_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class AskBlock(Base):
    """The owner blocked whoever wrote a message (they never learn who it is)."""

    __tablename__ = "ask_blocks"

    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    sender_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
