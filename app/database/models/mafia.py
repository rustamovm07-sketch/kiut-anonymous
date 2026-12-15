"""v24 Mafia: a live party game, in the Mini App (hosted by an admin) and in any Telegram group
the bot is in (started by the group's admins).

Mini App: the admin opens a lobby (rewards, phase lengths, optional "tell everyone" message),
people join, the admin starts it. Groups: /mafia opens the registration, roles and night moves
come in private messages, the talk and the vote happen in the group. Nights and days run on
timers. The winning side gets the rewards.

The owner's rule: when a game ends only WHO WON is kept. The losers' rows, every role, the game
chat (memory only) and the bot's game messages (group + private) are deleted; the game row keeps
the winning side, the winners keep a row (user, name, won). A cancelled game is deleted whole.

v24 also adds MassGift: "give Premium (and / or points) to everyone" from the admin panel.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, Boolean, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, BigIntPK, UTCDateTime, utcnow

MAFIA_LOBBY, MAFIA_RUNNING, MAFIA_FINISHED, MAFIA_CANCELLED = "lobby", "running", "finished", "cancelled"
MAFIA_STATUSES = (MAFIA_LOBBY, MAFIA_RUNNING, MAFIA_FINISHED, MAFIA_CANCELLED)
MAFIA_ROLES = ("civilian", "mafia", "don", "doctor", "detective")
SOURCE_MAFIA = "mafia"
SOURCE_GIFT_ALL = "gift_all"


class MafiaGame(Base):
    __tablename__ = "mafia_games"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    status: Mapped[str] = mapped_column(String(10), default=MAFIA_LOBBY, index=True)
    chat_id: Mapped[int | None] = mapped_column(BigInteger, index=True)  # Telegram group; None = the Mini App
    title: Mapped[str] = mapped_column(String(80), default="")
    winner: Mapped[str] = mapped_column(String(8), default="")  # "town" | "mafia" | "draw" | ""
    reward_points: Mapped[int] = mapped_column(Integer, default=0)  # each player of the winning side
    reward_premium_days: Mapped[int] = mapped_column(Integer, default=0)
    reward_gift: Mapped[str] = mapped_column(String(16), default="")
    play_points: Mapped[int] = mapped_column(Integer, default=0)  # everyone who played to the end
    max_players: Mapped[int] = mapped_column(Integer, default=20)
    night_seconds: Mapped[int] = mapped_column(Integer, default=60)
    day_seconds: Mapped[int] = mapped_column(Integer, default=90)
    vote_seconds: Mapped[int] = mapped_column(Integer, default=45)
    rounds: Mapped[int] = mapped_column(Integer, default=0)
    created_by: Mapped[int | None] = mapped_column(Integer)  # admin's Telegram id (log only)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    ended_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class MafiaPlayer(Base):
    __tablename__ = "mafia_players"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    game_id: Mapped[int] = mapped_column(ForeignKey("mafia_games.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    seat: Mapped[int] = mapped_column(Integer, default=0)
    name: Mapped[str] = mapped_column(String(40), default="")
    role: Mapped[str] = mapped_column(String(10), default="")
    alive: Mapped[bool] = mapped_column(Boolean, default=True)
    kicked: Mapped[bool] = mapped_column(Boolean, default=False)
    won: Mapped[bool] = mapped_column(Boolean, default=False)
    joined_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    __table_args__ = (UniqueConstraint("game_id", "user_id", name="uq_mafia_player"),)


class MassGift(Base):
    """One "gift to everyone" run. Users are handled in id order; `last_user_id` moves forward in
    the same transaction as the gifts, so a run stopped by a restart continues where it stopped
    and nobody gets the gift twice."""

    __tablename__ = "mass_gifts"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    segment: Mapped[str] = mapped_column(String(16), default="all")
    days: Mapped[int] = mapped_column(Integer, default=0)
    points: Mapped[int] = mapped_column(Integer, default=0)
    notify: Mapped[bool] = mapped_column(Boolean, default=True)
    status: Mapped[str] = mapped_column(String(12), default="running")  # running | done | interrupted | failed
    total: Mapped[int] = mapped_column(Integer, default=0)
    done: Mapped[int] = mapped_column(Integer, default=0)
    last_user_id: Mapped[int] = mapped_column(Integer, default=0)
    created_by: Mapped[int | None] = mapped_column(Integer)  # admin's Telegram id
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
