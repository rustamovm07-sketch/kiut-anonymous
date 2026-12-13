from __future__ import annotations

from datetime import datetime

from sqlalchemy import ForeignKey, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, BigIntPK, UTCDateTime, utcnow

MATCH_ACTIVE = "active"
MATCH_ENDED = "ended"


class ChatQueue(Base):
    """Users waiting for an anonymous chat partner. One row per user max."""

    __tablename__ = "chat_queue"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), unique=True
    )
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, index=True)


ORIGIN_QUEUE = "queue"    # both people were searching
ORIGIN_OPEN = "open"      # v6: the searcher was matched with someone who was not searching
ORIGIN_DIRECT = "direct"  # invite / dating match / friend
# v17: a staff member (admin / moderator) opened a chat with a person. The person sees
# "🛡 KIUT Administration" as the partner, never a stranger's profile. user_a = the staff member.
ORIGIN_STAFF = "staff"


class AnonymousMatch(Base):
    """A pair of users in an anonymous chat.

    v6: a user may have several active chats at once (limit per plan, checked in
    chat_service under the match lock); two people never share two active chats.
    """

    __tablename__ = "anonymous_matches"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    user_a_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    user_b_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    status: Mapped[str] = mapped_column(String(16), default=MATCH_ACTIVE, index=True)
    messages_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    started_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    ended_at: Mapped[datetime | None] = mapped_column(UTCDateTime, index=True)
    ended_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    end_reason: Mapped[str | None] = mapped_column(String(32))
    # v6: last message time (idle chats end automatically) and how the chat started.
    last_message_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    origin: Mapped[str] = mapped_column(String(16), default=ORIGIN_QUEUE, server_default=ORIGIN_QUEUE)

    __table_args__ = (
        Index("ix_anonymous_matches_user_a_started", "user_a_id", "started_at"),
        Index("ix_anonymous_matches_user_b_started", "user_b_id", "started_at"),
        Index("ix_anonymous_matches_user_a_status", "user_a_id", "status"),
        Index("ix_anonymous_matches_user_b_status", "user_b_id", "status"),
    )

    def partner_of(self, user_id: int) -> int | None:
        if self.user_a_id == user_id:
            return self.user_b_id
        if self.user_b_id == user_id:
            return self.user_a_id
        raise ValueError("user is not a participant of this match")

    def has_participant(self, user_id: int) -> bool:
        return user_id in (self.user_a_id, self.user_b_id)


class BlockedUser(Base):
    """`blocker` never gets matched with `blocked` again (both directions)."""

    __tablename__ = "blocked_users"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    blocker_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    blocked_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    match_id: Mapped[int | None] = mapped_column(
        ForeignKey("anonymous_matches.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    __table_args__ = (UniqueConstraint("blocker_id", "blocked_id"),)
