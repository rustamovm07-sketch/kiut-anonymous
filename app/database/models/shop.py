"""v17 shop: things bought for good (sticker packs) and points put on a game."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, ForeignKey, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, BigIntPK, UTCDateTime, utcnow

ITEM_STICKERS = "stickers"

STAKE_PENDING = "pending"  # the starter paid, the partner has not accepted yet
STAKE_ACTIVE = "active"  # both paid, the game runs
STAKE_DONE = "done"  # paid out (winner) or given back (draw / declined / chat ended)


class UserItem(Base):
    """Something a person owns for good, e.g. a sticker pack bought with Stars."""

    __tablename__ = "user_items"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(16))
    code: Mapped[str] = mapped_column(String(32))
    payment_id: Mapped[int | None] = mapped_column(ForeignKey("payments.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    __table_args__ = (UniqueConstraint("user_id", "kind", "code"), Index("ix_user_items_user", "user_id"))


class GameStake(Base):
    """Points both players put on a chat game; the winner takes them all (draw: both get theirs back).

    Kept in the database so nobody loses points when the server restarts mid-game."""

    __tablename__ = "game_stakes"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    event_id: Mapped[int] = mapped_column(BigInteger, unique=True)  # the game card id in the chat
    match_id: Mapped[int] = mapped_column(BigInteger, index=True)
    game: Mapped[str] = mapped_column(String(16))
    starter_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    partner_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    amount: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), default=STAKE_PENDING, index=True)
    winner_id: Mapped[int | None] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    settled_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
