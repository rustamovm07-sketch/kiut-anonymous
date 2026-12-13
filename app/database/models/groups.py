"""v10.5 group chats: 2-4 friends in one chat.

A group is made by one person from their friends (mutual friends only). Messages are kept
like the chat history (free: last CHAT_HISTORY_HOURS, Premium: CHAT_HISTORY_HOURS_PREMIUM
for the reader) and deleted with their files afterwards. Leaving members keep nothing.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, Float, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, BigIntPK, UTCDateTime, utcnow

GROUP_MSG_SYSTEM = "system"  # "X joined", "Y left" ... (sender_id is None)


class ChatGroup(Base):
    __tablename__ = "chat_groups"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(40), default="")
    emoji: Mapped[str] = mapped_column(String(8), default="👥")
    owner_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    last_message_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class ChatGroupMember(Base):
    __tablename__ = "chat_group_members"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    group_id: Mapped[int] = mapped_column(ForeignKey("chat_groups.id", ondelete="CASCADE"))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    joined_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    last_read_id: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")

    __table_args__ = (
        UniqueConstraint("group_id", "user_id", name="uq_group_member"),
        Index("ix_chat_group_members_user", "user_id"),
    )


class GroupMessage(Base):
    __tablename__ = "group_messages"

    # The id the chat hub gave the message (same id space as pair chats): not autoincrement.
    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=False)
    group_id: Mapped[int] = mapped_column(ForeignKey("chat_groups.id", ondelete="CASCADE"))
    sender_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(8), default="text")
    text: Mapped[str] = mapped_column(Text, default="")
    media: Mapped[str | None] = mapped_column(String(64))  # file name in MEDIA_DIR/chat
    duration: Mapped[float | None] = mapped_column(Float)
    reply: Mapped[str | None] = mapped_column(Text)  # JSON {"id", "text", "sender_id"}
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    __table_args__ = (
        Index("ix_group_messages_group", "group_id", "id"),
        Index("ix_group_messages_created", "created_at"),
    )
