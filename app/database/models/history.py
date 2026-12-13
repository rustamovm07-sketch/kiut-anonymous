"""v9: chat history kept on the server for a short time.

Before v9 the history lived only on the phone (Telegram may clear it, other devices
never had it, old photos were dropped). Now every text, photo and voice message of an
active chat is kept: free users see the last CHAT_HISTORY_HOURS (24 h), Premium the
last CHAT_HISTORY_HOURS_PREMIUM (120 h = 5 days). Older messages, and every message of
an ended chat, are deleted with their files. View-once photos are never stored.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, Float, ForeignKey, Index, String, Text, false
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, BigIntPK, UTCDateTime, utcnow

MSG_TEXT = "text"
MSG_IMAGE = "image"
MSG_VOICE = "voice"
MSG_STICKER = "sticker"  # v17: `text` holds the sticker code ("pack.n", see app.core.stickers)


class ChatMessage(Base):
    __tablename__ = "chat_messages"

    # The id the chat hub gave the message (also used by the apps): not autoincrement.
    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=False)
    match_id: Mapped[int] = mapped_column(ForeignKey("anonymous_matches.id", ondelete="CASCADE"))
    sender_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(8), default=MSG_TEXT)
    text: Mapped[str] = mapped_column(Text, default="")
    media: Mapped[str | None] = mapped_column(String(64))  # file name in MEDIA_DIR/chat
    duration: Mapped[float | None] = mapped_column(Float)
    spoiler: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    edited: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    reply: Mapped[str | None] = mapped_column(Text)  # JSON {"id", "text", "sender_id"}
    reactions: Mapped[str | None] = mapped_column(Text)  # JSON {"<user id>": "emoji"}
    # v10.5 "delete for me": ",<user id>,<user id>," of the people who removed it from their view
    hidden_for: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    __table_args__ = (
        Index("ix_chat_messages_match_id", "match_id", "id"),
        Index("ix_chat_messages_created", "created_at"),
    )
