"""v24 Mafia engine: rooms, timers, the database, rewards and the clean-up after every game.

A room is one live game: "app" (the Mini App game an admin hosts) or "g<chat_id>" (a Telegram
group). The rules are in mafia_game (no I/O). Each room has a "front" that shows the game:
  AppFront   - pushes each person's own view over the WebSocket, bot messages for offline people;
  GroupFront - (app.bot.mafia_group) messages in the group, roles and night moves in private.
Fronts are called in order through the room's outbox (one worker task per room), never under
the engine lock.

Privacy: a view never carries a role the viewer may not know (their own, mafia team mates,
the dead, everyone after the end; the host of the Mini App game sees all while not playing).

The owner's rule: when a game ends only who won is kept. The losers' rows and every role are
deleted, the chat and the event log are dropped, the group front deletes the bot's messages of
the game. A cancelled game is deleted whole.
"""

from __future__ import annotations

import asyncio
import itertools
import logging
import random
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.text import TASHKENT_TZ, clean_text, contains_link
from app.database.base import utcnow
from app.database.models import (
    MAFIA_CANCELLED,
    MAFIA_FINISHED,
    MAFIA_LOBBY,
    MAFIA_RUNNING,
    SOURCE_MAFIA,
    AppConfig,
    Gift,
    MafiaGame,
    MafiaPlayer,
    User,
)
from app.database.repositories import report_repo
from app.localization import t
from app.services import mafia_game as rules
from app.services.errors import ServiceError
from app.services.mafia_game import DAY, END, NIGHT, VOTE, Game, MafiaError, Player

logger = logging.getLogger(__name__)

APP = "app"
TITLE_MAX, NAME_MAX, TEXT_MAX = 80, 40, 300
CHAT_KEEP = 120  # chat lines a room keeps in memory
CHAT_SEND = 80  # ... and sends in a view
SAY_GAP = 1.0  # seconds between two messages of one person
EARLY_GRACE = 3.0  # everyone acted: the phase ends this many seconds later
EXTEND_MAX = 300
WATCH_TTL = 20 * 60  # a person who opened the game page gets its updates this long
END_KEEP = 20 * 60  # a finished room stays visible (results) this long
GROUP_LOBBY_TTL = 30 * 60  # a group registration nobody started is cancelled (and cleaned up) after this
APP_LOBBY_TTL = 24 * 3600
LIMITS = {  # field: (low, high, default)
    "reward_points": (0, 100_000, 0), "reward_premium_days": (0, 365, 0), "play_points": (0, 10_000, 0),
    "max_players": (rules.MIN_PLAYERS, rules.MAX_PLAYERS, 20),
    "night": (20, 180, 60), "day": (30, 300, 90), "vote": (15, 120, 45),
    # v24 (owner): the bot is the host - the lobby starts by itself this many seconds after enough
    # people joined (a full lobby starts in FULL_START seconds); an admin may still start it early
    "auto_start": (15, 600, 60),
}
FULL_START = 5
# Group games: the owner sets the points a winner gets (app_config); anti-farming rules below.
GROUP_POINTS_KEY = "mafia_group_points"
DEFAULT_GROUP_POINTS = 200
GROUP_POINTS_MAX = 5000
GROUP_DAILY_WINS = 3  # rewarded group wins per person per day
GROUP_MIN_REWARD = 5  # a group game pays only with this many players
GROUP_DEFAULTS = {"night": 60, "day": 90, "vote": 45, "max_players": 25, "auto_start": 90}
# v24.2 (owner): everyone can open a Mini App game (no prizes but the "free game" points, same
# anti-farming rules as groups); admins open the prize games and can turn an open one into one.
COMMUNITY_DEFAULTS = {"night": 60, "day": 90, "vote": 45, "max_players": 20, "auto_start": 60, "reward_points": 0,
                      "reward_premium_days": 0, "reward_gift": "", "play_points": 0, "title": "", "announce": False,
                      "community": True}
LAST_WORD_SECONDS = 60  # a player who just died may say one last thing this long
TOP_LIMIT = 10


def room_of_chat(chat_id: int) -> str:
    return f"g{chat_id}"


def fmt(n: int) -> str:
    return f"{n:,}".replace(",", " ")


def reward_text(lang: str, points: int = 0, days: int = 0, gift: str = "") -> str:
    """"+5 000 points, 👑 3 days of Premium, 🌹 a gift" in the person's language ("" if nothing)."""
    from app.services.luxe_service import GIFTS

    parts = []
    if points:
        parts.append(t(lang, "mafia_reward_points", n=fmt(points)))
    if days:
        parts.append(t(lang, "mafia_reward_days", n=days))
    if gift:
        parts.append(t(lang, "mafia_reward_gift", gift=GIFTS.get(gift, "🎁")))
    return ", ".join(parts)


@dataclass
class Room:
    key: str
    game_id: int
    cfg: dict
    game: Game
    front: object
    chat_id: int | None = None
    status: str = MAFIA_LOBBY
    ends_at: float | None = None
    chat: deque = field(default_factory=lambda: deque(maxlen=CHAT_KEEP))
    ids: itertools.count = field(default_factory=lambda: itertools.count(1))
    seen: int = 0  # game.events already handed to the front
    notes_seen: int = 0  # game.notes (private) already handed to the front
    last_words: dict = field(default_factory=dict)  # uid -> deadline: the just-dead may say one last thing
    version: int = 0
    result: dict | None = None  # after the end: {"winner", "winners": [...], "cancelled"}
    closed_at: float | None = None
    opened_at: float = field(default_factory=time.time)
    outbox: asyncio.Queue | None = None
    worker: asyncio.Task | None = None
    data: dict = field(default_factory=dict)  # the front's own (message ids, throttling ...)

    @property
    def live(self) -> bool:
        return self.status in (MAFIA_LOBBY, MAFIA_RUNNING)


def _int(data: dict, name: str) -> int:
    low, high, default = LIMITS[name]
    value = data.get(name, default)
    if isinstance(value, bool):
        raise ServiceError("mafia_bad_settings", 400)
    try:
        number = int(value if value not in (None, "") else default)
    except (TypeError, ValueError):
        raise ServiceError("mafia_bad_settings", 400) from None
    if not low <= number <= high:
        raise ServiceError("mafia_bad_settings", 400)
    return number


def settings_of(data: dict) -> dict:
    """Validate the admin's form (Mini App game)."""
    from app.services.luxe_service import GIFTS

    if not isinstance(data, dict):
        raise ServiceError("invalid", 400)
    gift = str(data.get("reward_gift") or "")
    if gift and gift not in GIFTS:
        raise ServiceError("mafia_bad_settings", 400)
    title = " ".join(clean_text(data.get("title") or "", TITLE_MAX).split())[:TITLE_MAX]
    cfg = {name: _int(data, name) for name in LIMITS}
    cfg.update(title=title, reward_gift=gift, announce=bool(data.get("announce")))
    return cfg


def _err(exc: MafiaError) -> ServiceError:
    return ServiceError(exc.code, 409)


class MafiaEngine:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession], settings, hub=None, notifier=None) -> None:
        self._sf = session_factory
        self.settings = settings
        self.hub = hub
        self.notifier = notifier
        self.rooms: dict[str, Room] = {}
        self._lock_obj: asyncio.Lock | None = None
        self._runners: dict[str, asyncio.Task] = {}
        self._wakes: dict[str, asyncio.Event] = {}
        self._watchers: dict[int, tuple[float, bool]] = {}  # user id -> (seen at, host view)
        self._reveal: dict[int, bool] = {}  # admin user id -> "show me every role" (owner: any time)
        self._last_say: dict[int, float] = {}
        self._tasks: set[asyncio.Task] = set()
        self.rng = random.Random()
        self.app_front = AppFront(self)
        self.group_points_cached = DEFAULT_GROUP_POINTS  # shown in views (no database in a view)

    @property
    def _lock(self) -> asyncio.Lock:
        if self._lock_obj is None:
            self._lock_obj = asyncio.Lock()
        return self._lock_obj

    def _spawn(self, coro) -> asyncio.Task:
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    # ------------------------------------------------------------------ lifecycle

    async def startup(self) -> None:
        """A restart loses running games (their timers and moves live in memory): delete them,
        like a cancelled game. An open Mini App lobby is restored with its players."""
        async with self._sf() as session:
            self.group_points_cached = await self.group_points(session)
            stale = list((await session.execute(select(MafiaGame.id).where(MafiaGame.status == MAFIA_RUNNING))).scalars())
            groups = list((await session.execute(select(MafiaGame.id).where(
                MafiaGame.status == MAFIA_LOBBY, MafiaGame.chat_id.is_not(None)))).scalars())
            if stale or groups:
                await session.execute(delete(MafiaGame).where(MafiaGame.id.in_(stale + groups)))
                await session.commit()
                logger.info("mafia: %s unfinished games removed after the restart", len(stale) + len(groups))
            row = await session.scalar(select(MafiaGame).where(
                MafiaGame.status == MAFIA_LOBBY, MafiaGame.chat_id.is_(None)).order_by(MafiaGame.id.desc()))
            if row is None or APP in self.rooms:
                return
            players = list((await session.execute(select(MafiaPlayer).where(
                MafiaPlayer.game_id == row.id).order_by(MafiaPlayer.id))).scalars())
            cfg = {"title": row.title, "reward_points": row.reward_points, "reward_premium_days": row.reward_premium_days,
                   "reward_gift": row.reward_gift, "play_points": row.play_points, "max_players": row.max_players,
                   "night": row.night_seconds, "day": row.day_seconds, "vote": row.vote_seconds, "announce": False,
                   "auto_start": LIMITS["auto_start"][2],
                   "community": not (row.reward_points or row.reward_premium_days or row.reward_gift)}
            game = Game([Player(uid=p.user_id, seat=i + 1, name=p.name) for i, p in enumerate(players)])
            room = self._open(Room(key=APP, game_id=row.id, cfg=cfg, game=game, front=self.app_front))
            self._lobby_timer(room)

    async def shutdown(self) -> None:
        for task in list(self._runners.values()) + list(self._tasks):
            task.cancel()
        for room in self.rooms.values():
            if room.worker is not None:
                room.worker.cancel()

    def _open(self, room: Room) -> Room:
        room.outbox = asyncio.Queue()
        room.worker = asyncio.create_task(self._work(room))
        self.rooms[room.key] = room
        return room

    async def _work(self, room: Room) -> None:
        """The room's front calls, one after another, in the order they were made."""
        while True:
            item = await room.outbox.get()
            if item is None:
                return
            name, args = item
            hook = getattr(room.front, name, None)
            if hook is None:
                continue
            try:
                await hook(room, *args)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("mafia front %s failed in room %s", name, room.key)

    def _emit(self, room: Room, name: str, *args) -> None:
        room.version += 1
        if room.outbox is not None:
            room.outbox.put_nowait((name, args))

    def _flush_events(self, room: Room) -> None:
        new = room.game.events[room.seen:]
        room.seen = len(room.game.events)
        if new:
            # v24.2: who just died may say one last thing (once, LAST_WORD_SECONDS)
            for e in new:
                if e["k"] in ("kill", "lynch"):
                    p = room.game.by_seat(e.get("seat"))
                    if p is not None and room.game.phase != END:
                        room.last_words[p.uid] = time.time() + LAST_WORD_SECONDS
            self._emit(room, "events", list(new))
        notes = room.game.notes[room.notes_seen:]
        room.notes_seen = len(room.game.notes)
        if notes:
            self._emit(room, "notes", list(notes))  # private: the detective's answer, "the lover kept you busy"

    def _drop(self, room: Room) -> None:
        if self.rooms.get(room.key) is room:
            del self.rooms[room.key]
        if room.outbox is not None:
            room.outbox.put_nowait(None)
        runner = self._runners.pop(room.key, None)
        if runner is not None and runner is not asyncio.current_task():
            runner.cancel()
        self._wakes.pop(room.key, None)

    def room(self, key: str) -> Room | None:
        room = self.rooms.get(key)
        if room is not None and room.closed_at is not None and time.time() - room.closed_at > END_KEEP:
            self._drop(room)
            return None
        return room

    def room_of_user(self, user_id: int) -> Room | None:
        for room in self.rooms.values():
            if room.live and room.game.by_uid(user_id) is not None:
                return room
        return None

    def _need(self, key: str, *statuses: str) -> Room:
        room = self.room(key)
        if room is None or (statuses and room.status not in statuses):
            raise ServiceError("mafia_no_game", 404)
        return room

    # ------------------------------------------------------------------ timers

    def _schedule(self, room: Room, seconds: float) -> None:
        room.ends_at = time.time() + seconds
        self._wake(room)

    def _wake(self, room: Room) -> None:
        event = self._wakes.get(room.key)
        if event is None:
            event = self._wakes[room.key] = asyncio.Event()
        runner = self._runners.get(room.key)
        if runner is None or runner.done():
            self._runners[room.key] = asyncio.create_task(self._run(room.key))
        event.set()

    def _shorten(self, room: Room) -> None:
        """Everyone acted / voted: end the phase in a moment (the last move is seen first)."""
        soon = time.time() + EARLY_GRACE
        if room.ends_at is None or room.ends_at > soon:
            room.ends_at = soon
            self._wake(room)

    async def _run(self, key: str) -> None:
        while True:
            event = self._wakes.get(key)
            room = self.rooms.get(key)
            if event is None or room is None or not room.live or room.ends_at is None:
                return
            event.clear()
            wait = room.ends_at - time.time()
            if wait > 0:
                try:
                    await asyncio.wait_for(event.wait(), wait)
                    continue
                except asyncio.TimeoutError:
                    pass
            async with self._lock:
                if (self.rooms.get(key) is room and room.live and room.ends_at is not None
                        and time.time() >= room.ends_at - 0.05):
                    try:
                        if room.status == MAFIA_LOBBY:
                            if len(room.game.players) >= rules.MIN_PLAYERS:
                                await self._start(room)  # the bot is the host: the countdown is over
                            else:
                                room.ends_at = None
                        else:
                            await self._advance(room)
                    except Exception:
                        logger.exception("mafia: advancing room %s failed", key)
                        room.ends_at = time.time() + 10

    def _phase_seconds(self, room: Room) -> int:
        return {NIGHT: room.cfg["night"], DAY: room.cfg["day"], VOTE: room.cfg["vote"]}.get(room.game.phase, 0)

    # ------------------------------------------------------------------ create / join

    async def create(self, key: str, cfg: dict, *, admin: User | None = None, chat_id: int | None = None,
                     front=None, creator_tg: int | None = None) -> Room:
        async with self._lock:
            old = self.room(key)
            if (old is not None and admin is not None and old.status == MAFIA_LOBBY and old.cfg.get("community")
                    and not cfg.get("community")):
                # v24.2: an admin turns the open everyone-game into a prize game - the players stay
                await self._upgrade(old, cfg, admin)
                room = old
                if key == APP and cfg.get("announce"):
                    self._spawn(self.app_front.announce(room))
                return room
            if old is not None and old.live:
                raise ServiceError("mafia_exists", 409)
            if old is not None:
                self._drop(old)
            async with self._sf() as session:
                row = MafiaGame(
                    status=MAFIA_LOBBY, chat_id=chat_id, title=cfg.get("title", ""),
                    reward_points=cfg.get("reward_points", 0), reward_premium_days=cfg.get("reward_premium_days", 0),
                    reward_gift=cfg.get("reward_gift", ""), play_points=cfg.get("play_points", 0),
                    max_players=cfg["max_players"], night_seconds=cfg["night"], day_seconds=cfg["day"],
                    vote_seconds=cfg["vote"], created_by=creator_tg if creator_tg is not None else (admin.telegram_id if admin else None),
                )
                session.add(row)
                if admin is not None:
                    report_repo.add_admin_log(session, admin.telegram_id, "mafia_create", None,
                                              f"points={row.reward_points} days={row.reward_premium_days} gift={row.reward_gift or '-'}")
                await session.commit()
                game_id = row.id
            room = self._open(Room(key=key, game_id=game_id, cfg=cfg, game=Game([]), front=front or self.app_front,
                                   chat_id=chat_id))
            room.data["creator_tg"] = creator_tg if creator_tg is not None else (admin.telegram_id if admin else None)
            self._emit(room, "opened")
            self._emit(room, "changed")
        if key == APP and cfg.get("announce"):
            self._spawn(self.app_front.announce(room))
        return room

    async def _upgrade(self, room: Room, cfg: dict, admin: User) -> None:
        """Under the lock: the everyone-lobby gets the admin's prizes and settings."""
        cfg = {**cfg, "community": False}
        async with self._sf() as session:
            await session.execute(update(MafiaGame).where(MafiaGame.id == room.game_id).values(
                title=cfg.get("title", ""), reward_points=cfg["reward_points"], reward_premium_days=cfg["reward_premium_days"],
                reward_gift=cfg["reward_gift"], play_points=cfg["play_points"], max_players=cfg["max_players"],
                night_seconds=cfg["night"], day_seconds=cfg["day"], vote_seconds=cfg["vote"], created_by=admin.telegram_id))
            report_repo.add_admin_log(session, admin.telegram_id, "mafia_create", None,
                                      f"upgraded points={cfg['reward_points']} days={cfg['reward_premium_days']}")
            await session.commit()
        room.cfg = cfg
        room.ends_at = None
        self._lobby_timer(room)
        self._emit(room, "changed")

    async def play(self, user: User, name: str = "") -> Room:
        """v24.2 "Play": join the open Mini App game, or open one (everyone may) and join it."""
        room = self.room(APP)
        if room is None or not room.live:
            try:
                await self.create(APP, dict(COMMUNITY_DEFAULTS), creator_tg=user.telegram_id)
            except ServiceError as exc:
                if exc.code != "mafia_exists":  # someone opened it at the same moment: just join
                    raise
        return await self.join(APP, user, name)

    async def join(self, key: str, user: User, name: str = "") -> Room:
        async with self._lock:
            room = self._need(key, MAFIA_LOBBY)
            if room.game.by_uid(user.id) is not None:
                raise ServiceError("mafia_joined", 409)
            if self.room_of_user(user.id) is not None:
                raise ServiceError("mafia_busy", 409)
            if len(room.game.players) >= room.cfg["max_players"]:
                raise ServiceError("mafia_full", 409)
            name = " ".join(clean_text(name or "", NAME_MAX).split())[:NAME_MAX]
            async with self._sf() as session:
                session.add(MafiaPlayer(game_id=room.game_id, user_id=user.id, seat=len(room.game.players) + 1, name=name))
                await session.commit()
            room.game.players.append(Player(uid=user.id, seat=len(room.game.players) + 1, name=name))
            self._lobby_timer(room)
            self._emit(room, "changed")
            return room

    def _lobby_timer(self, room: Room) -> None:
        """The bot hosts: enough people -> the start countdown runs; full -> start in a moment;
        too few again (someone left) -> the countdown stops."""
        if room.status != MAFIA_LOBBY:
            return
        n = len(room.game.players)
        if n < rules.MIN_PLAYERS:
            room.ends_at = None
        elif n >= room.cfg["max_players"]:
            soon = time.time() + FULL_START
            room.ends_at = min(room.ends_at or soon, soon)
        elif room.ends_at is None:
            room.ends_at = time.time() + room.cfg.get("auto_start", LIMITS["auto_start"][2])
        self._wake(room)

    async def leave(self, key: str, user_id: int) -> None:
        async with self._lock:
            room = self._need(key, MAFIA_LOBBY)
            if room.game.by_uid(user_id) is None:
                raise ServiceError("mafia_not_playing", 409)
            await self._remove_from_lobby(room, user_id)

    async def _remove_from_lobby(self, room: Room, user_id: int) -> None:
        async with self._sf() as session:
            await session.execute(delete(MafiaPlayer).where(MafiaPlayer.game_id == room.game_id, MafiaPlayer.user_id == user_id))
            await session.commit()
        room.game.players = [p for p in room.game.players if p.uid != user_id]
        for i, p in enumerate(room.game.players):
            p.seat = i + 1
        self._reseat_chat(room)
        self._lobby_timer(room)
        self._emit(room, "changed")

    @staticmethod
    def _reseat_chat(room: Room) -> None:
        """Seats change (someone left the lobby, the roles were dealt): chat lines follow their author."""
        authors = room.data.get("authors", {})
        for msg in room.chat:
            p = room.game.by_uid(authors.get(msg["id"], -1))
            if p is not None:
                msg["seat"] = p.seat

    # ------------------------------------------------------------------ play

    async def start(self, key: str, admin: User | None = None) -> Room:
        async with self._lock:
            room = self._need(key, MAFIA_LOBBY)
            await self._start(room, admin)
            return room

    async def _start(self, room: Room, admin: User | None = None) -> None:
        """Under the lock: deal the roles, night 1 (an admin's button or the lobby countdown)."""
        if len(room.game.players) < rules.MIN_PLAYERS:
            raise ServiceError("mafia_few_players", 409)
        room.game.deal(self.rng)
        self._reseat_chat(room)
        async with self._sf() as session:
            await session.execute(update(MafiaGame).where(MafiaGame.id == room.game_id).values(
                status=MAFIA_RUNNING, started_at=utcnow(), rounds=room.game.round))
            for p in room.game.players:
                await session.execute(update(MafiaPlayer).where(
                    MafiaPlayer.game_id == room.game_id, MafiaPlayer.user_id == p.uid).values(seat=p.seat, role=p.role))
            if admin is not None:
                report_repo.add_admin_log(session, admin.telegram_id, "mafia_start", None, f"players={len(room.game.players)}")
            await session.commit()
        room.status = MAFIA_RUNNING
        self._schedule(room, self._phase_seconds(room))
        self._emit(room, "started")
        self._flush_events(room)
        self._emit(room, "changed")

    async def act(self, key: str, user_id: int, seat: object) -> dict:
        async with self._lock:
            room = self._need(key, MAFIA_RUNNING)
            try:
                result = room.game.act(user_id, seat)
            except MafiaError as exc:
                raise _err(exc) from None
            if room.game.night_done():
                self._shorten(room)
            self._emit(room, "acted", user_id, result)
            self._emit(room, "changed")
            return result

    async def vote(self, key: str, user_id: int, seat: object) -> None:
        async with self._lock:
            room = self._need(key, MAFIA_RUNNING)
            try:
                room.game.vote(user_id, seat)
            except MafiaError as exc:
                raise _err(exc) from None
            if room.game.votes_done():
                self._shorten(room)
            self._emit(room, "changed")

    def can_say(self, room: Room, user_id: int, host: bool) -> str | None:
        """The channel this person may write to now ("all" / "mafia"), None = read only."""
        me = room.game.by_uid(user_id)
        if room.status == MAFIA_LOBBY:
            return "all" if me is not None or host else None
        if room.status != MAFIA_RUNNING:
            return None  # the game is over: its chat is deleted, nothing new is written
        if me is not None and not me.alive and room.last_words.get(user_id, 0) > time.time():
            return "last"  # v24.2: one last word right after dying
        if me is None or not me.alive:
            return "all" if host and me is None else None
        if room.game.phase == NIGHT:
            return "mafia" if me.team == rules.MAFIA else None
        return "all"

    def _text(self, user_id: int, text: object) -> str:
        body = clean_text(text, TEXT_MAX).strip()
        if not body:
            raise ServiceError("too_short", 400)
        if len(body) > TEXT_MAX:
            raise ServiceError("too_long", 400)
        if self.settings.chat_block_links and contains_link(body):
            raise ServiceError("links_blocked", 400)
        now = time.time()
        if now - self._last_say.get(user_id, 0) < SAY_GAP:
            raise ServiceError("throttled", 429)
        self._last_say[user_id] = now
        return body

    async def group_text(self, user_id: int, text: object) -> str | None:
        """v24.2 groups: a private message to the bot from a player is their last word (just died)
        or, at night, a message to the mafia team mates. Returns what it was, None = not a game text."""
        async with self._lock:
            room = self.room_of_user(user_id)
            if room is None or room.chat_id is None or room.status != MAFIA_RUNNING:
                return None
            me = room.game.by_uid(user_id)
            if me is None:
                return None
            if not me.alive and room.last_words.get(user_id, 0) > time.time():
                body = self._text(user_id, text)
                room.last_words.pop(user_id, None)
                self._emit(room, "last_word", me.seat, me.name, body)
                return "last"
            if me.alive and room.game.phase == NIGHT and me.team == rules.MAFIA and len(room.game.alive_with(*rules.MAFIA_TEAM)) > 1:
                body = self._text(user_id, text)
                self._emit(room, "mafia_chat", user_id, body)
                return "mafia"
            return None

    async def say(self, key: str, user_id: int, text: object, host: bool = False) -> dict:
        async with self._lock:
            room = self._need(key)
            if room.chat_id is not None:
                raise ServiceError("mafia_no_game", 404)  # group games talk in the group itself
            channel = self.can_say(room, user_id, host)
            if channel is None:
                raise ServiceError("mafia_silent", 409)
            body = self._text(user_id, text)
            now = time.time()
            me = room.game.by_uid(user_id)
            last = channel == "last"
            if last:
                room.last_words.pop(user_id, None)
                channel = "all"
            msg = {"id": next(room.ids), "ch": channel, "text": body, "ts": int(now * 1000),
                   "seat": me.seat if me else 0, "name": me.name if me else "", "host": me is None}
            if last:
                msg["last"] = True
            room.chat.append(msg)
            if me is not None:  # who wrote it (server side only): seats change when the roles are dealt
                room.data.setdefault("authors", {})[msg["id"]] = user_id
            self._emit(room, "said", msg)
            return msg

    async def _advance(self, room: Room) -> None:
        """Called under the lock: the phase is over."""
        game = room.game
        game.advance(self.rng)
        if game.phase == END:
            await self._finish(room)
            return
        async with self._sf() as session:
            await self._save_players(session, room)
            await session.commit()
        self._schedule(room, self._phase_seconds(room))
        self._flush_events(room)
        self._emit(room, "changed")

    async def _save_players(self, session: AsyncSession, room: Room) -> None:
        await session.execute(update(MafiaGame).where(MafiaGame.id == room.game_id).values(rounds=room.game.round))
        for p in room.game.players:
            if not p.alive:
                await session.execute(update(MafiaPlayer).where(
                    MafiaPlayer.game_id == room.game_id, MafiaPlayer.user_id == p.uid).values(alive=False, kicked=p.kicked))

    # ------------------------------------------------------------------ host

    async def next_phase(self, key: str) -> None:
        """End the phase now; in the lobby: start the game now (when enough people joined)."""
        async with self._lock:
            room = self._need(key, MAFIA_LOBBY, MAFIA_RUNNING)
            if room.status == MAFIA_LOBBY:
                await self._start(room)
                return
            await self._advance(room)

    async def sweep(self) -> None:
        """Every minute (maintenance loop): a lobby nobody started is cancelled (its messages are
        cleaned up like any cancelled game); finished rooms leave memory."""
        now = time.time()
        for room in list(self.rooms.values()):
            ttl = GROUP_LOBBY_TTL if room.chat_id is not None or room.cfg.get("community") else APP_LOBBY_TTL
            if room.status == MAFIA_LOBBY and room.ends_at is None and now - room.opened_at > ttl:
                try:
                    await self.cancel(room.key)
                except ServiceError:
                    pass
            elif room.closed_at is not None and now - room.closed_at > END_KEEP:
                async with self._lock:
                    if self.rooms.get(room.key) is room:
                        self._drop(room)

    async def extend(self, key: str, seconds: int = 30) -> None:
        async with self._lock:
            room = self._need(key, MAFIA_RUNNING)
            seconds = max(10, min(int(seconds or 30), 120))
            left = (room.ends_at or time.time()) - time.time()
            room.ends_at = time.time() + min(EXTEND_MAX, max(0, left) + seconds)
            self._wake(room)
            self._emit(room, "changed")

    async def kick(self, key: str, seat: object) -> None:
        async with self._lock:
            room = self._need(key, MAFIA_LOBBY, MAFIA_RUNNING)
            if not isinstance(seat, int) or isinstance(seat, bool):
                raise ServiceError("invalid", 400)
            target = room.game.by_seat(seat)
            if target is None:
                raise ServiceError("mafia_bad_target", 409)
            if room.status == MAFIA_LOBBY:
                await self._remove_from_lobby(room, target.uid)
                return
            try:
                room.game.kick(seat)
            except MafiaError as exc:
                raise _err(exc) from None
            if room.game.phase == END:
                await self._finish(room)
                return
            async with self._sf() as session:
                await self._save_players(session, room)
                await session.commit()
            if room.game.phase == NIGHT and room.game.night_done() or room.game.phase == VOTE and room.game.votes_done():
                self._shorten(room)
            self._flush_events(room)
            self._emit(room, "changed")

    async def cancel(self, key: str, admin: User | None = None) -> None:
        """Stop the game: it is deleted whole (nobody won, nothing is kept)."""
        async with self._lock:
            room = self._need(key, MAFIA_LOBBY, MAFIA_RUNNING)
            async with self._sf() as session:
                await session.execute(delete(MafiaGame).where(MafiaGame.id == room.game_id))
                if admin is not None:
                    report_repo.add_admin_log(session, admin.telegram_id, "mafia_cancel", None, f"room={room.key}")
                await session.commit()
            self._close(room, {"winner": None, "winners": [], "cancelled": True})
            self._emit(room, "cancelled")
            self._emit(room, "changed")

    def _close(self, room: Room, result: dict) -> None:
        room.status = MAFIA_CANCELLED if result.get("cancelled") else MAFIA_FINISHED
        room.result = result
        room.ends_at = None
        room.closed_at = time.time()
        room.chat.clear()
        room.data.pop("authors", None)
        runner = self._runners.pop(room.key, None)
        if runner is not None and runner is not asyncio.current_task():
            runner.cancel()

    # ------------------------------------------------------------------ the end

    async def group_points(self, session: AsyncSession) -> int:
        row = await session.get(AppConfig, GROUP_POINTS_KEY)
        try:
            return max(0, min(GROUP_POINTS_MAX, int(row.value))) if row is not None else DEFAULT_GROUP_POINTS
        except (TypeError, ValueError):
            return DEFAULT_GROUP_POINTS

    async def set_group_points(self, session: AsyncSession, admin: User, points: object) -> int:
        if isinstance(points, bool) or not isinstance(points, int) or not 0 <= points <= GROUP_POINTS_MAX:
            raise ServiceError("mafia_bad_settings", 400)
        row = await session.get(AppConfig, GROUP_POINTS_KEY)
        if row is None:
            session.add(AppConfig(key=GROUP_POINTS_KEY, value=str(points)))
        else:
            row.value = str(points)
        report_repo.add_admin_log(session, admin.telegram_id, "mafia_group_points", None, str(points))
        await session.commit()
        self.group_points_cached = points
        return points

    async def _group_wins_today(self, session: AsyncSession, user_id: int) -> int:
        """Rewarded wins of "free" games today (groups and the everyone-games of the app)."""
        start = datetime.now(TASHKENT_TZ).replace(hour=0, minute=0, second=0, microsecond=0)
        free = or_(MafiaGame.chat_id.is_not(None), and_(MafiaGame.reward_points == 0, MafiaGame.reward_premium_days == 0,
                                                        MafiaGame.reward_gift == ""))
        return int(await session.scalar(
            select(func.count(MafiaPlayer.id)).join(MafiaGame, MafiaGame.id == MafiaPlayer.game_id).where(
                MafiaPlayer.user_id == user_id, MafiaPlayer.won.is_(True), free,
                MafiaGame.ended_at >= start - timedelta(seconds=1))) or 0)

    async def _finish(self, room: Room) -> None:
        """Under the lock: pay the winners, keep only who won, delete everything else."""
        game = room.game
        winners = game.winners()
        winner_ids = {p.uid for p in winners}
        paid: dict[int, dict] = {}
        async with self._sf() as session:
            users = {u.id: u for u in (await session.execute(
                select(User).where(User.id.in_([p.uid for p in game.players])))).scalars()}
            if room.chat_id is None and not room.cfg.get("community"):
                cfg = room.cfg  # an admin's prize game
                for p in game.players:
                    user = users.get(p.uid)
                    if user is None or p.kicked:
                        continue
                    won = p.uid in winner_ids
                    points = (cfg["reward_points"] if won else 0) + cfg["play_points"]
                    days = cfg["reward_premium_days"] if won else 0
                    gift = cfg["reward_gift"] if won else ""
                    await self._pay(session, user, points, days, gift)
                    paid[p.uid] = {"points": points, "days": days, "gift": gift}
            else:
                points = await self.group_points(session)
                if points and len(game.players) >= GROUP_MIN_REWARD:
                    for p in winners:
                        user = users.get(p.uid)
                        if user is None or await self._group_wins_today(session, p.uid) >= GROUP_DAILY_WINS:
                            continue
                        await self._pay(session, user, points, 0, "")
                        paid[p.uid] = {"points": points, "days": 0, "gift": ""}
            # keep only who won: the winners' rows (no role), the winning side; the rest is deleted
            await session.execute(delete(MafiaPlayer).where(
                MafiaPlayer.game_id == room.game_id, MafiaPlayer.user_id.not_in(winner_ids or {-1})))
            await session.execute(update(MafiaPlayer).where(MafiaPlayer.game_id == room.game_id).values(
                role="", won=True, alive=True, kicked=False, seat=0))
            await session.execute(update(MafiaGame).where(MafiaGame.id == room.game_id).values(
                status=MAFIA_FINISHED, winner=game.winner or rules.DRAW, ended_at=utcnow(), rounds=game.round))
            await session.commit()
        result = {
            "winner": game.winner,
            "winners": [{"seat": p.seat, "name": p.name, "uid": p.uid, "role": p.role, "solo": p.solo_win} for p in winners],
            "paid": paid,
            "players": [p.uid for p in game.players],
            "cancelled": False,
        }
        self._close(room, result)
        self._flush_events(room)
        self._emit(room, "finished", result)
        self._emit(room, "changed")
        game.events.clear()
        room.seen = 0

    async def _pay(self, session: AsyncSession, user: User, points: int, days: int, gift: str) -> None:
        from app.services import billing_service

        if points:
            await session.execute(update(User).where(User.id == user.id).values(points=User.points + points))
        if days:
            await billing_service.extend_premium(session, user, days, SOURCE_MAFIA)
        if gift:
            session.add(Gift(from_id=None, to_id=user.id, gift=gift, anonymous=True))

    # ------------------------------------------------------------------ views (Mini App)

    def watch(self, user_id: int, host: bool) -> None:
        self._watchers[user_id] = (time.time(), host)

    def host_view(self, room: Room, user_id: int, host: bool) -> bool:
        """Admins (the owner's rule) see every role whenever they want: on by default while not
        playing, a switch while playing."""
        if not host:
            return False
        return self._reveal.get(user_id, room.game.by_uid(user_id) is None)

    def set_reveal(self, user_id: int, on: bool) -> bool:
        self._reveal[user_id] = bool(on)
        return bool(on)

    def recipients(self, room: Room) -> dict[int, bool]:
        """Who gets this room's updates: its players and the people who opened the page."""
        now = time.time()
        for uid in [u for u, (seen, _) in self._watchers.items() if now - seen > WATCH_TTL]:
            del self._watchers[uid]
        out = {uid: host for uid, (_, host) in self._watchers.items()}
        for p in room.game.players:
            out.setdefault(p.uid, False)
        if room.result:
            for uid in room.result.get("players", []):
                out.setdefault(uid, False)
        return out

    def role_visible(self, room: Room, viewer: Player | None, p: Player, host_view: bool) -> bool:
        if room.status != MAFIA_RUNNING:
            return False  # lobby: nobody has a role yet; after the end roles are not kept
        if host_view or not p.alive:
            return True
        if viewer is not None and (viewer.uid == p.uid or (viewer.team == rules.MAFIA and p.team == rules.MAFIA)):
            return True
        return False

    def view(self, room: Room | None, user_id: int, host: bool = False) -> dict:
        if room is None:
            return {"game": None, "host": host}
        game = room.game
        me = game.by_uid(user_id)
        host_view = self.host_view(room, user_id, host)  # admins: every role, whenever they want
        info = {
            "id": room.game_id, "status": room.status, "phase": game.phase, "round": game.round,
            "ends_at": int(room.ends_at * 1000) if room.ends_at else None, "now": int(time.time() * 1000),
            "title": room.cfg.get("title", ""), "max_players": room.cfg["max_players"],
            "rewards": {"points": room.cfg.get("reward_points", 0), "premium_days": room.cfg.get("reward_premium_days", 0),
                        "gift": room.cfg.get("reward_gift") or None},
            "play_points": room.cfg.get("play_points", 0),
            "seconds": {"night": room.cfg["night"], "day": room.cfg["day"], "vote": room.cfg["vote"]},
            "players_n": len(game.players), "alive_n": len(game.alive()),
            "mafia_n": len(game.alive_with(*rules.MAFIA_TEAM)) if room.status == MAFIA_RUNNING else None,
            "min_players": rules.MIN_PLAYERS, "v": room.version,
            # v24.2: an everyone-game (no prizes): winners get the "free game" points (5+ players)
            "community": bool(room.cfg.get("community")), "free_points": self.group_points_cached,
            "free_min_players": GROUP_MIN_REWARD,
            "roles": sorted({p.role for p in game.players if p.role}) if room.status == MAFIA_RUNNING else [],
        }
        tally = game.tally() if game.phase == VOTE else {}
        mafia_view = me is not None and room.status == MAFIA_RUNNING and me.team == rules.MAFIA
        players = []
        for p in game.players if room.status in (MAFIA_LOBBY, MAFIA_RUNNING) else []:
            item = {"seat": p.seat, "name": p.name, "alive": p.alive, "me": me is not None and p.uid == me.uid}
            if self.role_visible(room, me, p, host_view):
                item["role"] = p.role
                if p.kicked:
                    item["kicked"] = True
            if game.phase == VOTE:
                item["votes"] = tally.get(p.seat, 0)
                if p.uid in game.votes and p.alive:
                    item["vote_for"] = game.votes[p.uid]
            if game.phase == NIGHT and (mafia_view or host_view) and p.uid in game.kills and p.team == rules.MAFIA:
                item["pick"] = game.kills[p.uid]
            players.append(item)
        mine = None
        if me is not None and room.status == MAFIA_RUNNING:
            action = None
            if me.alive and game.phase == NIGHT and me.role in rules.NIGHT_ROLES:
                kind = rules.ACTION_OF[me.role]
                target = {"kill": game.kills.get(me.uid), "heal": game.heal, "check": game.check, "visit": game.visit,
                          "maniac": game.maniac_kill}[kind]
                action = {"kind": kind, "target": target}
            mine = {
                "seat": me.seat, "role": me.role, "team": me.team, "alive": me.alive, "action": action,
                "vote": game.votes.get(me.uid) if game.phase == VOTE else None,
                "last_heal": game.last_heal if me.role == "doctor" else None,
                "last_visit": game.last_visit if me.role == "lover" else None,
                "checks": [{"round": r, "seat": s, "role": role, "mafia": rules.team_of(role) == rules.MAFIA}
                           for r, s, role in game.checks] if me.role == "detective" else [],
                "notes": [{k: v for k, v in n.items() if k != "uid"} for n in game.notes if n["uid"] == me.uid][-10:],
            }
        elif me is not None:
            mine = {"seat": me.seat, "role": None, "alive": True}
        chat = []
        if room.status in (MAFIA_LOBBY, MAFIA_RUNNING):
            for msg in list(room.chat)[-CHAT_SEND:]:
                if msg["ch"] == "mafia" and not (mafia_view or host_view):
                    continue
                chat.append(msg)
        result = None
        if room.result is not None:
            r = room.result
            result = {"winner": r.get("winner"), "cancelled": r.get("cancelled", False),
                      "winners": [{"seat": w["seat"], "name": w["name"], "me": w["uid"] == user_id, "role": w.get("role"),
                                   "solo": w.get("solo", False)} for w in r.get("winners", [])],
                      "paid": r.get("paid", {}).get(user_id), "played": user_id in r.get("players", [])}
        return {
            "game": info, "players": players, "me": mine, "chat": chat,
            "events": list(game.events) if room.status == MAFIA_RUNNING else [],
            "can_say": self.can_say(room, user_id, host), "host": host, "host_view": host_view,
            "result": result, "in_other": bool((other := self.room_of_user(user_id)) is not None and other is not room),
        }

    async def history(self, session: AsyncSession, limit: int = 20) -> list[dict]:
        rows = list((await session.execute(select(MafiaGame).where(MafiaGame.status == MAFIA_FINISHED).order_by(
            MafiaGame.id.desc()).limit(limit))).scalars())
        ids = [r.id for r in rows]
        winners: dict[int, list[str]] = {}
        if ids:
            for game_id, name in (await session.execute(select(MafiaPlayer.game_id, MafiaPlayer.name).where(
                    MafiaPlayer.game_id.in_(ids), MafiaPlayer.won.is_(True)))).all():
                winners.setdefault(game_id, []).append(name)
        return [{"id": r.id, "title": r.title, "winner": r.winner, "group": r.chat_id is not None,
                 "ended": r.ended_at.isoformat() if r.ended_at else None, "rounds": r.rounds,
                 "winners": winners.get(r.id, [])} for r in rows]

    async def top(self, session: AsyncSession, chat_id: int | None = None, limit: int = TOP_LIMIT,
                  user_id: int | None = None) -> dict:
        """v24.2 the best players: wins counted from the kept winners' rows (nothing else is stored).
        chat_id: only that Telegram group; None: every game."""
        conds = [MafiaPlayer.won.is_(True), MafiaGame.status == MAFIA_FINISHED]
        if chat_id is not None:
            conds.append(MafiaGame.chat_id == chat_id)
        wins = func.count(MafiaPlayer.id).label("wins")
        rows = (await session.execute(
            select(MafiaPlayer.user_id, wins, func.max(MafiaPlayer.id).label("last"))
            .join(MafiaGame, MafiaGame.id == MafiaPlayer.game_id).where(*conds)
            .group_by(MafiaPlayer.user_id).order_by(wins.desc(), func.max(MafiaPlayer.id)).limit(limit))).all()
        names = {}
        if rows:
            names = dict((await session.execute(select(MafiaPlayer.id, MafiaPlayer.name).where(
                MafiaPlayer.id.in_([r.last for r in rows])))).all())
        items = [{"place": i + 1, "name": names.get(r.last) or "", "wins": int(r.wins), "me": r.user_id == user_id}
                 for i, r in enumerate(rows)]
        mine = None
        if user_id is not None:
            mine = int(await session.scalar(select(func.count(MafiaPlayer.id)).join(
                MafiaGame, MafiaGame.id == MafiaPlayer.game_id).where(*conds, MafiaPlayer.user_id == user_id)) or 0)
        return {"items": items, "my_wins": mine}


class AppFront:
    """The Mini App game: views over the WebSocket, bot messages for people with the app closed."""

    def __init__(self, engine: MafiaEngine) -> None:
        self.engine = engine

    @property
    def hub(self):
        return self.engine.hub

    @property
    def notifier(self):
        return self.engine.notifier

    async def _push_all(self, room: Room) -> None:
        if self.hub is None:
            return
        for uid, host in self.engine.recipients(room).items():
            if self.hub.is_online(uid):
                await self.hub.send(uid, {"type": "mafia", "state": self.engine.view(room, uid, host)})

    async def changed(self, room: Room) -> None:
        await self._push_all(room)

    async def said(self, room: Room, msg: dict) -> None:
        if self.hub is None:
            return
        for uid, host in self.engine.recipients(room).items():
            if msg["ch"] == "mafia":
                p = room.game.by_uid(uid)
                if not ((p is not None and p.team == rules.MAFIA) or self.engine.host_view(room, uid, host)):
                    continue
            if self.hub.is_online(uid):
                await self.hub.send(uid, {"type": "mafia_msg", "game": room.game_id, "msg": msg})

    def _ping(self, uid: int, key: str, **kwargs) -> None:
        if self.notifier is not None and not (self.hub is not None and self.hub.is_online(uid)):
            self.notifier.user(uid, key, force=True, go="mafia", **kwargs)

    async def started(self, room: Room) -> None:
        # no role in the bot chat (nothing to clean up later): "it started, see your role in the app"
        if self.notifier is None:
            return
        for p in room.game.players:
            self.notifier.user(p.uid, "notify_mafia_started", force=True, go="mafia", n=len(room.game.players))

    async def events(self, room: Room, events: list[dict]) -> None:
        kinds = {e["k"] for e in events}
        if "night" in kinds:
            for p in room.game.alive_with(*rules.NIGHT_ROLES):
                self._ping(p.uid, "notify_mafia_night")
        if "vote" in kinds:
            for p in room.game.alive():
                self._ping(p.uid, "notify_mafia_vote")

    async def finished(self, room: Room, result: dict) -> None:
        if self.notifier is None:
            return
        async with self.engine._sf() as session:
            users = {u.id: u for u in (await session.execute(select(User).where(User.id.in_(result["players"])))).scalars()}
        winners = {w["uid"] for w in result["winners"]}
        for uid in result["players"]:
            user = users.get(uid)
            if user is None:
                continue
            lang = user.language or "uz"
            pay = result["paid"].get(uid) or {}
            rewards = reward_text(lang, pay.get("points", 0), pay.get("days", 0), pay.get("gift", ""))
            if result["winner"] == rules.DRAW:
                key = "notify_mafia_draw"
            else:
                key = "notify_mafia_won" if uid in winners else "notify_mafia_lost"
            self.notifier.user(uid, key, force=True, go="mafia", side=t(lang, f"mafia_side_{result['winner']}")
                               if result["winner"] in (rules.TOWN, rules.MAFIA) else "", rewards=rewards or "—")

    async def cancelled(self, room: Room) -> None:
        if self.notifier is None:
            return
        for p in room.game.players:
            self.notifier.user(p.uid, "notify_mafia_cancelled", force=True)

    async def announce(self, room: Room) -> None:
        """"Mafia is open, join!" to everyone (paced, respects the notification switch)."""
        from app.services import admin_service

        notifier = self.notifier
        if notifier is None or getattr(notifier, "bot", None) is None:
            return
        send_now = getattr(notifier, "send_now", None)
        gap = 1 / max(1, getattr(self.engine.settings, "broadcast_rate_per_second", 20))
        last_id, sent = 0, 0
        try:
            while True:
                async with self.engine._sf() as session:
                    rows = list((await session.execute(select(User).where(
                        User.id > last_id, *admin_service._segment_filter("all", utcnow())).order_by(User.id).limit(200))).scalars())
                if not rows:
                    break
                for user in rows:
                    last_id = user.id
                    if self.engine.rooms.get(room.key) is not room or room.status != MAFIA_LOBBY:
                        return  # started or cancelled meanwhile: stop inviting
                    if room.game.by_uid(user.id) is not None:
                        continue
                    lang = user.language or "uz"
                    rewards = reward_text(lang, room.cfg["reward_points"], room.cfg["reward_premium_days"], room.cfg["reward_gift"])
                    kwargs = {"rewards": rewards or "—", "go": "mafia"}
                    if send_now is not None:
                        await send_now(user.id, "notify_mafia_open", **kwargs)
                    else:
                        notifier.user(user.id, "notify_mafia_open", **kwargs)
                    sent += 1
                    await asyncio.sleep(gap)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("mafia announcement failed")
        finally:
            logger.info("mafia game id=%s announced to %s users", room.game_id, sent)
