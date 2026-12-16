"""Real-time anonymous chat over WebSocket (v6: several chats at once).

The database stays the source of truth for queue/matches/blocks/reports (via
chat_service and moderation_service). The hub keeps only live state in memory:
open sockets, who is chatting with whom, and a buffer of messages for people
whose app is closed. Message contents are never written to disk.

Every chat event carries `match_id`; a client may have many chats open.

Protocol (JSON over one WebSocket):
  client -> server: auth, ping, search, cancel_search, message (text|image|voice), typing, read,
                    react, unsend, edit, game, icebreaker, wyr_vote, pin, burst, contact, friend,
                    invite, invite_answer, invite_cancel, direct, next, stop, block, report
  server -> client: ready, pong, searching, idle, matched, partner, message, ack, typing, read,
                    partner_status, partner_premium, ended, blocked, reported, search_timeout,
                    limit, banned, deleted, error (+ the extras above)
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import contextlib
import itertools
import json
import logging
import os
import random
import shutil
import tempfile
import time
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import timedelta, timezone
from typing import Any, Callable

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from starlette.websockets import WebSocket, WebSocketDisconnect, WebSocketState

from app.core import plans, stickers
from app.core.config import Settings
from app.core.security import RateLimiter
from app.core.text import contains_link  # noqa: F401  (re-exported for tests)
from app.core.text import tashkent_date
from app.database.base import utcnow
from app.database.models import REPORT_REASONS, User
from app.database.repositories import chat_repo, user_repo
from app.services import (
    chat_history_service,
    chat_service,
    groupchat_service,
    media_service,
    moderation_service,
    profile_service,
    streak_service,
    user_service,
)
from app.services.chat_service import DirectStatus, EndReason, SearchStatus
from app.services.errors import ServiceError
from app.services.moderation_service import ReportStatus

logger = logging.getLogger(__name__)

MAX_TEXT = 2000
MAX_CAPTION = 500
MAX_IMAGE_BYTES = 1_500_000
MAX_PENDING = 300
MAX_PENDING_BYTES = 12 * 1024 * 1024  # media kept for one offline person
AUTH_TIMEOUT = 10
MAX_CONNS_PER_USER = 5  # v24
TYPING_INTERVAL = 2.0
REACTIONS = ("❤️", "😂", "😮", "😢", "🔥", "👍")
UNSEND_WINDOW = 3600  # seconds a sender can take a message back
EDIT_WINDOW = 900  # v6: everyone can edit for 15 minutes ...
PREMIUM_EDIT_WINDOW = 48 * 3600  # ... Premium for 48 hours
ICEBREAKERS = 30  # app_ice_1 .. app_ice_30 in the locale files
TRUTHS = 20  # app_truth_1 .. app_truth_20
DARES = 20  # app_dare_1 .. app_dare_20
WYR = 20  # app_wyr_N_a / app_wyr_N_b
BURSTS = ("❤️", "🔥", "🎉", "😂", "👑", "💎", "🌹", "✨")  # Premium super reactions
# v9 "get closer" games. Both answer in secret; the answers open when both have picked.
#   match - same answer?            (app_match_N, options a/b/c)
#   guess - the starter answers about themself, the partner guesses (app_guess_N, a/b/c)
#   who   - "which of us ...?"      (app_who_N, me / you)
#   never - "never have I ever"     (app_never_N, yes / no)
#   quiz  - general knowledge, one right answer (QUIZ_ANSWERS)
DUO_GAMES = {"match": 24, "guess": 16, "who": 20, "never": 24, "quiz": 24}
DUO_PICKS = {"match": ("a", "b", "c"), "guess": ("a", "b", "c"), "who": ("me", "you"), "never": ("yes", "no"),
             "quiz": ("a", "b", "c")}
# The right option of app_quiz_1 .. app_quiz_24 (the texts are in the locale files).
QUIZ_ANSWERS = "bacbacbcabcabacbcabacbca"
# v9 fun two-player games (turn based, the server keeps the board and checks every move)
BOARD_GAMES = ("ttt", "c4", "numduel", "react", "memory")
# v10 memory: 16 cards face down, find the two same ones. The server alone knows the layout;
# a card's picture is sent only when it is turned over.
#   duel - classic turns: a pair is a point and one more go, a miss passes the turn;
#   coop - "together": each flips one card of the pair, both try to clear the board in few moves.
MEMORY_THEMES = {
    "fruit": ("🍎", "🍌", "🍇", "🍓", "🍒", "🍑", "🍍", "🥝", "🍉", "🍐", "🍋", "🥥"),
    "sticker": ("🐶", "🐱", "🦊", "🐼", "🐸", "🦄", "🐵", "🐧", "🐨", "🐯", "🐰", "🐙"),
}
MEMORY_MODES = ("duel", "coop")
MEMORY_PAIRS = 8
MEMORY_PEEK = 1.2  # seconds two different cards stay face up
C4_COLS, C4_ROWS = 7, 6
NUMDUEL_MAX = 100
REACT_MIN_WAIT, REACT_MAX_WAIT, REACT_TIMEOUT = 2.0, 5.0, 8.0
EMOJI_RIDDLES = 24  # app_emoji_N (emoji) / app_emoji_N_a (answer)
TTT_LINES = ((0, 1, 2), (3, 4, 5), (6, 7, 8), (0, 3, 6), (1, 4, 7), (2, 5, 8), (0, 4, 8), (2, 4, 6))
CLOSER_LEVELS = 3
CLOSER_PER_LEVEL = 10  # app_closer_1..30 (level L: (L-1)*10+1 .. L*10)
COMPLIMENTS = 12  # app_compliment_N
MAX_DUO_PER_CHAT = 40
BURST_INTERVAL = 3.0
INVITE_TTL = 120  # seconds an invite stays open while the invitee is online
INVITE_TTL_OFFLINE = 600  # ... and while they still have to open the app
MAX_REPLY_PREVIEW = 120
SEARCH_ALERT_GLOBAL_GAP = 60  # seconds between two "someone is searching" alert waves
FILTER_KEYS = ("gender", "course", "faculty")
MESSAGE_PING_GAP = 180  # seconds between two "new message" bot pings per chat
OPEN_ACTIVE_DAYS = 30  # open search: only people active in the last N days
OPEN_PING_GAP = 20 * 60  # an offline person gets at most one open chat per 20 minutes
# v17: clearer voice messages - the app records at 96 kbit/s (was 32) and the server keeps
# 96 kbit/s MP3 at 48 kHz (was 48 kbit/s).
# v24.2 (owner: "the clearest voice possible"): the app records at 128 kbit/s; the server keeps
# 128 kbit/s MP3 and cleans the voice (see VOICE_FILTER). Ceiling 192 kbit/s: some phones record more.
VOICE_BYTES_PER_SECOND = 24000
VOICE_TRANSCODE_TIMEOUT = 30
VOICE_BITRATE = "128k"
# The voice chain: rumble below 80 Hz and hiss above 15 kHz go, a light noise clean-up (the phone
# already removed most of it - more would sound "underwater"), a gentle compressor so quiet and
# loud words are equally clear, the same loudness for every message, no clipping.
VOICE_FILTER = ("highpass=f=80,lowpass=f=15000,afftdn=nr=8:nf=-35,"
                "acompressor=threshold=-21dB:ratio=2.5:attack=8:release=120:makeup=1.5,"
                "loudnorm=I=-16:TP=-1.5:LRA=9,alimiter=limit=0.95")
# v17 points stakes on the two-player games: both put the same points, the winner takes both.
STAKE_GAMES = ("ttt", "c4", "numduel", "react", "memory")
STAKE_MIN, STAKE_MAX = 10, 1000
STAKE_ANSWER_TTL = 600  # seconds the partner has to accept; then the stake goes back
# v17: what the person sees as the partner in a chat a staff member opened with them
STAFF_CARD = {"id": 0, "staff": True, "incognito": False, "nickname": None, "premium": False}

_IMAGE_SIGNATURES: tuple[tuple[bytes, str], ...] = (
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"\x89PNG\r\n\x1a\n", "image/png"),
)


def detect_image(data: bytes) -> str | None:
    for signature, mime in _IMAGE_SIGNATURES:
        if data.startswith(signature):
            return mime
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def detect_audio(data: bytes) -> str | None:
    """Audio container from the first bytes (what browsers' MediaRecorder produce + mp3)."""
    if data.startswith(b"\x1a\x45\xdf\xa3"):
        return "audio/webm"
    if data.startswith(b"OggS"):
        return "audio/ogg"
    if data[4:8] == b"ftyp":
        return "audio/mp4"
    if data.startswith(b"ID3") or (len(data) > 1 and data[0] == 0xFF and data[1] & 0xE0 == 0xE0):
        return "audio/mpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        return "audio/wav"
    return None


async def transcode_to_mp3(data: bytes) -> bytes | None:
    """Re-encode a voice message to MP3 (plays on every phone). None if ffmpeg is missing / fails."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return None
    fd, path = tempfile.mkstemp(prefix="kiut-voice-")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        proc = await asyncio.create_subprocess_exec(
            # v17: cut rumble below 70 Hz, even out the loudness, 48 kHz mono 96 kbit/s
            ffmpeg, "-hide_banner", "-loglevel", "error", "-i", path, "-vn",
            "-af", VOICE_FILTER, "-ac", "1", "-ar", "48000",
            "-b:a", VOICE_BITRATE, "-f", "mp3", "pipe:1",
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL, stdin=asyncio.subprocess.DEVNULL,
        )
        try:
            out, _ = await asyncio.wait_for(proc.communicate(), VOICE_TRANSCODE_TIMEOUT)
        except asyncio.TimeoutError:
            proc.kill()
            return None
        return out if proc.returncode == 0 and out else None
    except Exception:
        logger.exception("voice transcode failed")
        return None
    finally:
        with contextlib.suppress(OSError):
            os.unlink(path)


@dataclass(eq=False)
class Connection:
    ws: WebSocket
    user_id: int
    send_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    opened: float = field(default_factory=time.monotonic)  # v24: the oldest is closed first

    async def send(self, payload: dict[str, Any]) -> bool:
        if self.ws.client_state != WebSocketState.CONNECTED:
            return False
        try:
            async with self.send_lock:
                await self.ws.send_text(json.dumps(payload, ensure_ascii=False))
            return True
        except Exception:  # connection dropped mid-send
            return False


class ChatHub:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        settings: Settings,
        limiter: RateLimiter,
        authenticate: Callable[[str], Any],
    ) -> None:
        self._sf = session_factory
        self._settings = settings
        self._limiter = limiter
        self._authenticate = authenticate  # auth string -> TelegramIdentity (raises on failure)
        self.bot = None  # aiogram Bot, set by the runner (used for admin notifications)
        self.notifier = None  # app.bot.notifier.Notifier, set by the runner
        # match_id -> {user_id: nickname of their partner} for dating chats
        self._labels: dict[int, dict[int, str]] = {}

        self._conns: dict[int, set[Connection]] = defaultdict(set)
        # user_id -> {match_id: partner_id}: every chat the user is in (v6: several)
        self._chats: dict[int, dict[int, int]] = {}
        self._queued: set[int] = set()
        self._pending: dict[int, list[dict]] = defaultdict(list)
        self._pending_bytes: dict[int, int] = defaultdict(int)
        self._last_typing: dict[tuple[int, int], float] = {}
        self._user_locks: dict[int, asyncio.Lock] = defaultdict(asyncio.Lock)
        # Message ids start at the current time in ms: v6 chats survive restarts, so ids must never repeat.
        self._ids = itertools.count(int(time.time() * 1000))
        # user_id -> ChatPrefs (Premium privacy switches), loaded lazily, refreshed on settings change
        self._prefs: dict[int, user_service.ChatPrefs] = {}
        # Premium search filters of queued users: user_id -> {"gender": "f", "course": 2, ...}
        self._filters: dict[int, dict] = {}
        # match_id -> {message_id: (sender_id, unix time)} for unsend / edit / reactions
        self._msgs: dict[int, dict[int, tuple[int, float]]] = defaultdict(dict)
        # match_id -> users who asked to exchange Telegram contacts
        self._contact_req: dict[int, set[int]] = defaultdict(set)
        # Chat invites (online list / friends): invite_id -> {"from", "to", "expires", "friend"}
        self._invites: dict[int, dict] = {}
        self._invite_ids = itertools.count(1)
        self._alerted: dict[int, float] = {}
        self._last_alert_wave = 0.0
        # match_id -> {user_id: "rock" | "paper" | "scissors"} while one side has not chosen yet
        self._rps: dict[int, dict[int, str]] = {}
        self._wyr: dict[int, set[int]] = {}  # match_id -> "would you rather" event ids
        # v9: per chat and game, the cards not shown yet (no repeats until all were shown)
        self._decks: dict[tuple[int, str], list[int]] = {}
        # v9 duo games: event id -> {match, game, value, starter, picks{user: pick}}
        self._duo: dict[int, dict[str, Any]] = {}
        # v9 board games (x-o, four in a row, number duel, reaction duel): event id -> state
        self._boards: dict[int, dict[str, Any]] = {}
        self._last_burst: dict[int, float] = {}
        self._background: set[asyncio.Task] = set()
        # (user_id, match_id) -> last "new message" bot ping; user_id -> open-chat pings (unix times)
        self._pinged: dict[tuple[int, int], float] = {}
        # v8 streaks: (sender, partner) pairs already counted today (one DB write per person per day)
        self._streak_seen: set[tuple[int, int]] = set()
        self._streak_day = None
        self._open_pings: dict[int, list[float]] = defaultdict(list)
        # v10 admin live view: match_id -> admin user ids who watch that chat right now
        self._watchers: dict[int, set[int]] = {}
        # v10.5 group chats: group_id -> member user ids (loaded lazily, dropped on every change)
        self._groups: dict[int, list[int]] = {}
        # v17 staff chats: match_id -> the staff member's user id (the other side sees "Administration")
        self._staff: dict[int, int] = {}

    # ------------------------------------------------------------------ info

    def online_count(self) -> int:
        return len(self._conns)

    def is_online(self, user_id: int) -> bool:
        return bool(self._conns.get(user_id))

    def online_ids(self) -> list[int]:
        return list(self._conns)

    def presence(self, user_id: int) -> str:
        """"chat" | "searching" | "online" | "offline" - shown on open profiles."""
        if user_id in self._queued:
            return "searching"
        if not self.is_online(user_id):
            return "offline"
        return "chat" if self._chats.get(user_id) else "online"

    def searching_count(self) -> int:
        return len(self._queued)

    def chats_of(self, user_id: int) -> dict[int, int]:
        return dict(self._chats.get(user_id) or {})

    # -------------------------------------------------------- chat bookkeeping

    def _link(self, match_id: int, a: int, b: int) -> None:
        self._chats.setdefault(a, {})[match_id] = b
        self._chats.setdefault(b, {})[match_id] = a

    def _unlink(self, match_id: int, *user_ids: int) -> None:
        for uid in user_ids:
            chats = self._chats.get(uid)
            if chats is not None:
                chats.pop(match_id, None)
                if not chats:
                    self._chats.pop(uid, None)
            self._last_typing.pop((uid, match_id), None)
            self._pinged.pop((uid, match_id), None)
            # Buffered messages stay: someone who was offline still reads what was written.
        self._labels.pop(match_id, None)
        self._staff.pop(match_id, None)
        self._msgs.pop(match_id, None)
        self._contact_req.pop(match_id, None)
        self._rps.pop(match_id, None)
        self._wyr.pop(match_id, None)
        for key in [k for k in self._decks if k[0] == match_id]:
            self._decks.pop(key, None)
        for eid in [e for e, d in self._duo.items() if d["match"] == match_id]:
            self._duo.pop(eid, None)
        for eid in [e for e, d in self._boards.items() if d["match"] == match_id]:
            state = self._boards.pop(eid, None)
            if state and state.get("stake") and not state.get("settled"):
                # v17: the chat ended mid-game - both get their points back (a leaver who
                # ended it was already settled as the loser in _end)
                state["settled"] = True
                self._spawn(self._refund_stake(eid))
        watchers = self._watchers.pop(match_id, None)
        if watchers:
            self._spawn(self._tell_watchers(match_id, watchers, {"type": "admin_watch_end", "match_id": match_id}))

    def _chat_of(self, user_id: int, data: dict | None) -> tuple[int, int] | None:
        """(match_id, partner_id) the event is about. Without match_id: the only open chat."""
        chats = self._chats.get(user_id) or {}
        raw = data.get("match_id") if isinstance(data, dict) else None
        if isinstance(raw, int) and not isinstance(raw, bool):
            return (raw, chats[raw]) if raw in chats else None
        if raw is None and len(chats) == 1:
            return next(iter(chats.items()))
        return None

    # ----------------------------------------------------------- preferences

    async def _prefs_for(self, user_id: int, session: AsyncSession | None = None) -> user_service.ChatPrefs | None:
        prefs = self._prefs.get(user_id)
        if prefs is None:
            if session is None:
                async with self._sf() as own:
                    prefs = await user_service.chat_prefs(own, user_id)
            else:
                prefs = await user_service.chat_prefs(session, user_id)
            if prefs is not None:
                self._prefs[user_id] = prefs
        return prefs

    async def _is_premium(self, user_id: int) -> bool:
        prefs = await self._prefs_for(user_id)
        return bool(prefs is not None and prefs.active(True))

    async def refresh_prefs(self, user_id: int) -> None:
        """Settings or Premium changed: reload, and update the partners' premium badge."""
        self._prefs.pop(user_id, None)
        await self._prefs_for(user_id)
        premium = await self._partner_premium(user_id)
        for match_id, partner_id in self.chats_of(user_id).items():
            await self.send(partner_id, {"type": "partner_premium", "match_id": match_id, "premium": premium})

    async def _partner_premium(self, partner_id: int) -> bool:
        prefs = await self._prefs_for(partner_id)
        return bool(prefs and prefs.active(prefs.badge))

    async def startup(self) -> None:
        async with self._sf() as session:
            cleared = await chat_service.reset_live_state(session)
            refunded = await self._refund_open_stakes(session)
        if refunded:
            logger.info("startup: %s game stakes given back (the games were lost with the restart)", refunded)
        if cleared:
            logger.info("startup: cleared %s queue entries left over from the previous run", cleared)

    async def shutdown(self) -> None:
        for task in list(self._background):
            task.cancel()
        for conns in list(self._conns.values()):
            for conn in list(conns):
                with contextlib.suppress(Exception):
                    await conn.ws.close(code=1001)

    # -------------------------------------------------------------- delivery

    async def send(self, user_id: int, payload: dict[str, Any], buffer: bool = False) -> bool:
        conns = list(self._conns.get(user_id, ()))
        delivered = False
        for conn in conns:
            delivered = await conn.send(payload) or delivered
        if not delivered and buffer:
            self._buffer(user_id, payload)
        return delivered

    def _buffer(self, user_id: int, payload: dict[str, Any]) -> None:
        pending = self._pending[user_id]
        if len(pending) >= MAX_PENDING:
            pending.pop(0)
        size = len(payload.get("image") or "") + len(payload.get("audio") or "")
        if size and self._pending_bytes[user_id] + size > MAX_PENDING_BYTES:
            # Too much media waiting: keep the message, drop the heavy part.
            payload = {k: v for k, v in payload.items() if k not in ("image", "audio")}
            payload["expired"] = True
            size = 0
        self._pending_bytes[user_id] += size
        pending.append(payload)

    def _take_pending(self, user_id: int) -> list[dict]:
        self._pending_bytes.pop(user_id, None)
        return self._pending.pop(user_id, [])

    # ------------------------------------------------------------ connection

    async def serve(self, ws: WebSocket) -> None:
        await ws.accept()
        try:
            raw = await asyncio.wait_for(ws.receive_text(), AUTH_TIMEOUT)
            message = json.loads(raw)
            if message.get("type") != "auth":
                raise ValueError("auth expected")
            identity = self._authenticate(str(message.get("auth", "")))
        except Exception:
            guard = getattr(self, "guard", None)
            if guard is not None:  # v24: many failed logins from one address -> it is blocked for a while
                guard.auth_failed(ws.client.host if ws.client else None)
            await self._reject(ws, "auth")
            return

        async with self._sf() as session:
            user = await user_repo.get_by_telegram_id(session, identity.telegram_id)
            if user is None or not user.is_registered:
                await self._reject(ws, "not_registered")
                return
            if user.is_banned_now():
                await self._reject(ws, "banned")
                return
            user_id = user.id
            await self._sync_state(session, user_id)
            self._prefs.pop(user_id, None)  # fresh Premium state on every (re)connect
            await self._prefs_for(user_id, session)

        conn = Connection(ws=ws, user_id=user_id)
        # v24: at most MAX_CONNS_PER_USER open sockets per person (phone + computer + a few tabs);
        # the oldest one is closed with 4003 (the app does not reconnect it) - one account cannot
        # pile up thousands of sockets.
        while len(self._conns.get(user_id, ())) >= MAX_CONNS_PER_USER:
            oldest = min(self._conns[user_id], key=lambda c: c.opened)  # a set has no order
            self._conns[user_id].discard(oldest)
            with contextlib.suppress(Exception):
                await oldest.ws.close(code=4003)
        was_offline = not self._conns.get(user_id)
        # "ready" is always the first frame: events for this person that come while the
        # snapshot is built wait on the lock and follow it (the client upserts chats anyway).
        async with conn.send_lock:
            self._conns[user_id].add(conn)
            snapshot = await self._snapshot(user_id)
            with contextlib.suppress(Exception):
                await ws.send_text(json.dumps(snapshot, ensure_ascii=False))
        for invite_id, inv in list(self._invites.items()):
            if inv["to"] == user_id and inv["expires"] > time.time():
                await conn.send(await self._invite_payload(invite_id, inv))
        if was_offline:
            for match_id, partner_id in self.chats_of(user_id).items():
                await self.send(partner_id, {"type": "partner_status", "match_id": match_id, "online": True})

        try:
            while True:
                raw = await ws.receive_text()
                try:
                    data = json.loads(raw)
                except ValueError:
                    continue
                if isinstance(data, dict):
                    await self.handle(user_id, data)
        except WebSocketDisconnect:
            pass
        except RuntimeError as exc:
            # Starlette raises RuntimeError('... Need to call "accept" first') when the
            # socket was already closed (e.g. by shutdown or a duplicate close) - not a bug.
            if "accept" not in str(exc) and "disconnect" not in str(exc).lower():
                logger.exception("websocket loop failed for user id=%s", user_id)
        except Exception:
            logger.exception("websocket loop failed for user id=%s", user_id)
        finally:
            await self._unregister(conn)

    async def _reject(self, ws: WebSocket, code: str) -> None:
        with contextlib.suppress(Exception):
            await ws.send_text(json.dumps({"type": "error", "code": code}))
            await ws.close(code=4001)

    async def _sync_state(self, session: AsyncSession, user_id: int) -> None:
        live = {}
        for match in await chat_repo.get_active_matches(session, user_id):
            partner_id = match.partner_of(user_id)
            if partner_id is not None:
                live[match.id] = partner_id
                if match.origin == "staff" and match.user_a_id is not None:
                    self._staff[match.id] = match.user_a_id
        for match_id in set(self._chats.get(user_id) or {}) - set(live):
            self._unlink(match_id, user_id, self._chats[user_id][match_id])
        for match_id, partner_id in live.items():
            self._link(match_id, user_id, partner_id)
        if await chat_repo.get_queue_entry(session, user_id) is not None:
            self._queued.add(user_id)
        else:
            self._queued.discard(user_id)

    async def _chat_entry(self, session: AsyncSession, user_id: int, match_id: int, partner_id: int) -> dict:
        prefs = await self._prefs_for(partner_id, session)
        staff_id = self._staff.get(match_id)
        if staff_id is not None and staff_id == partner_id:
            # v17: the person talks to the administration - never shown as a stranger's profile
            return {"match_id": match_id, "partner": dict(STAFF_CARD), "partner_online": self.is_online(partner_id),
                    "partner_premium": False, "nickname": None, "staff_chat": "them"}
        entry = {
            "match_id": match_id,
            "partner": await self._card(session, partner_id, user_id),
            "partner_online": self.is_online(partner_id),
            "partner_premium": bool(prefs and prefs.active(prefs.badge)),
            "nickname": self._labels.get(match_id, {}).get(user_id),
        }
        if staff_id is not None:
            entry["staff_chat"] = "me"  # the staff side: "you write as the administration"
        if self._settings.chat_streaks:  # v8 🔥
            entry["streak"] = await streak_service.view_for_pair(session, user_id, partner_id)
        return entry

    async def _snapshot(self, user_id: int) -> dict[str, Any]:
        chats = []
        async with self._sf() as session:
            for match_id, partner_id in self.chats_of(user_id).items():
                chats.append(await self._chat_entry(session, user_id, match_id, partner_id))
            # v9: newest stored message of each chat (previews on a new phone / after a reinstall)
            lasts = await chat_history_service.last_messages(session, [c["match_id"] for c in chats], user_id)
            for entry in chats:
                row = lasts.get(entry["match_id"])
                if row is not None:
                    entry["last"] = {
                        "id": row.id, "kind": row.kind, "mine": row.sender_id == user_id,
                        "text": "" if row.spoiler else (row.text or "")[:120],
                        "ts": int((row.created_at if row.created_at.tzinfo else row.created_at.replace(tzinfo=timezone.utc)).timestamp() * 1000),
                    }
            limit = await self._chat_limit(session, user_id)
        return {
            "type": "ready",
            "online": self.online_count(),
            "state": "searching" if user_id in self._queued else "idle",
            "chats": chats,
            "chat_limit": limit,
            "pending": self._take_pending(user_id),
        }

    async def _chat_limit(self, session: AsyncSession, user_id: int) -> int:
        user = await user_repo.get_by_id(session, user_id)
        return chat_service.chat_limit(self._settings, user) if user is not None else 0

    async def _unregister(self, conn: Connection) -> None:
        user_id = conn.user_id
        conns = self._conns.get(user_id)
        if conns is not None:
            conns.discard(conn)
            if conns:
                return
            del self._conns[user_id]
        for match_id, partner_id in self.chats_of(user_id).items():
            await self.send(partner_id, {"type": "partner_status", "match_id": match_id, "online": False})
        if not self._chats.get(user_id):
            self._prefs.pop(user_id, None)
        # An admin who closed the app stops watching (the live view needs an open socket).
        for match_id in [m for m, ids in self._watchers.items() if user_id in ids]:
            self._watchers[match_id].discard(user_id)
            if not self._watchers[match_id]:
                del self._watchers[match_id]
        # Background search: a queued user stays in the queue with the app closed;
        # the bot tells them when a partner is found (until the search times out).

    # --------------------------------------------------------------- actions

    async def handle(self, user_id: int, data: dict[str, Any]) -> None:
        kind = data.get("type")
        if kind == "ping":
            await self.send(user_id, {"type": "pong", "online": self.online_count()})
            return
        if kind == "typing":
            await self._typing(user_id, data)
            return
        if kind == "read":
            await self._read(user_id, data)
            return
        if kind == "group_typing":
            await self._group_typing(user_id, data)
            return

        window = self._settings.rate_limit_window_seconds
        if not await self._limiter.hit(f"ws:{user_id}", self._settings.rate_limit_messages, window):
            await self.send(user_id, {"type": "error", "code": "throttled", "client_id": str(data.get("client_id", ""))[:64]})
            return

        handlers = {
            "search": self._search,
            "cancel_search": self._cancel_search,
            "message": self._message,
            "react": self._react,
            "unsend": self._unsend,
            "edit": self._edit,
            "game": self._game,
            "icebreaker": self._icebreaker,
            "wyr_vote": self._wyr_vote,
            "duo_pick": self._duo_pick,  # v9 "get closer" games
            "board_move": self._board_move,  # v9 x-o, four in a row, number duel, reaction duel
            "stake_answer": self._stake_answer,  # v17 accept / decline a points stake
            "pin": self._pin,
            "burst": self._burst,
            "contact": self._contact,
            "friend": self._friend,
            "invite": self._invite,
            "invite_answer": self._invite_answer,
            "invite_cancel": self._invite_cancel,
            "next": self._next,
            "stop": self._stop,
            "stop_many": self._stop_many,  # v10.5: delete several chats from the list at once
            "group_message": self._group_message,  # v10.5 group chats
            "block": self._block,
            "report": self._report,
            "direct": self._direct,
        }
        handler = handlers.get(kind)
        if handler is None:
            return
        async with self._user_locks[user_id]:
            await handler(user_id, data)

    # ---------------------------------------------------------------- search

    def _read_filters(self, user: User, data: dict | None) -> dict:
        """Premium search filters (gender / course / faculty); ignored on the free plan."""
        filters: dict[str, Any] = {}
        raw = (data or {}).get("filters") if isinstance(data, dict) else None
        if isinstance(raw, dict) and user.has_premium():
            if raw.get("gender") in ("m", "f"):
                filters["gender"] = raw["gender"]
            if isinstance(raw.get("course"), int) and 1 <= raw["course"] <= 6:
                filters["course"] = raw["course"]
            if isinstance(raw.get("faculty"), str) and raw["faculty"]:
                filters["faculty"] = raw["faculty"][:32]
        return filters

    async def _search(self, user_id: int, data: dict | None = None) -> None:
        async with self._sf() as session:
            user = await user_repo.get_by_id(session, user_id)
            if user is None:
                return
            if user.is_banned_now():
                await self.send(user_id, {"type": "banned"})
                return
            if user_id in self._queued:
                await self.send(user_id, {"type": "searching", "waiting": self._waiting_count(user_id)})
                return
            limit = chat_service.chat_limit(self._settings, user)
            if await chat_repo.count_active(session, user_id) >= limit:
                await self.send(user_id, {"type": "limit", "kind": "chats", "limit": limit,
                                          "premium": user.has_premium()})
                return
            # Free plan: a few searches per hour (Premium: unlimited).
            if not await profile_service.consume(session, self._settings, user, "searches"):
                info = await profile_service.limits(session, self._settings, user)
                await self.send(user_id, {"type": "limit", "kind": "searches",
                                          "limit": self._settings.free_hourly_searches,
                                          "period": "hour",
                                          "reset_at": info["searches_reset_at"]})
                return
            filters = self._read_filters(user, data)
            if filters:
                self._filters[user_id] = filters
            else:
                self._filters.pop(user_id, None)
            prefs = await self._prefs_for(user_id, session)
            language = user.language if prefs is not None and prefs.active(prefs.same_language) else None
            # v7 order: 1) online and searching, 2) online, not searching (open chat),
            # 3) searching with the app closed, 4) recently active people (bot ping).
            online_open: list[int] = []
            if self._settings.open_search:
                online_open = await self._open_candidates(session, user, language, online_only=True)
            rank = self._ranker(user_id, language, online_only=bool(online_open))
            result = await chat_service.search(session, user, None, prefer_language=language, rank=rank,
                                               settings=self._settings)

            if result.status is SearchStatus.MATCHED:
                match_id, partner_id = result.match.id, result.partner.id
                for uid in (user_id, partner_id):
                    self._queued.discard(uid)
                    self._filters.pop(uid, None)
                self._link(match_id, user_id, partner_id)
                await self._send_matched(user_id, match_id, partner_id, open_room=True)
                await self._send_matched(partner_id, match_id, user_id, open_room=True)
                if not self.is_online(partner_id) and self.notifier is not None:
                    # Found while their app was closed (background search): ping them.
                    self.notifier.user(partner_id, "notify_match_found", kind="matches")
                return
            if result.status is SearchStatus.CHAT_LIMIT:
                await self.send(user_id, {"type": "limit", "kind": "chats", "limit": limit,
                                          "premium": user.has_premium()})
                return
            if result.status is SearchStatus.QUEUED and self._settings.open_search:
                # v6 open search: nobody else is searching - start a chat with someone who joined the bot.
                opened = await self._open_search(session, user, language, online_open)
                if opened is not None:
                    match_id, partner_id = opened
                    self._queued.discard(user_id)
                    self._filters.pop(user_id, None)
                    self._link(match_id, user_id, partner_id)
                    await self._send_matched(user_id, match_id, partner_id, open_room=True)
                    await self._send_matched(partner_id, match_id, user_id, open_room=False, incoming=True)
                    if not self.is_online(partner_id) and self.notifier is not None:
                        self.notifier.user(partner_id, "notify_open_chat", kind="matches")
                    return
        self._queued.add(user_id)
        await self.send(user_id, {"type": "searching", "waiting": self._waiting_count(user_id)})
        if result.status is SearchStatus.QUEUED:
            self._spawn_search_alert(user_id)

    async def _open_search(
        self, session: AsyncSession, user: User, language: str | None, online_first: list[int] | None = None
    ) -> tuple[int, int] | None:
        """Open a chat with someone who is not searching: online people first, then
        recently active ones (they get a bot message)."""
        ranked = online_first or await self._open_candidates(session, user, language, online_only=False)
        if not ranked:
            return None
        result = await chat_service.start_open(session, user, ranked[:10], self._settings)
        if result.status is not SearchStatus.MATCHED and online_first:
            # The online people were taken meanwhile: fall back to everyone.
            ranked = await self._open_candidates(session, user, language, online_only=False)
            if not ranked:
                return None
            result = await chat_service.start_open(session, user, ranked[:10], self._settings)
        if result.status is not SearchStatus.MATCHED:
            return None
        partner_id = result.partner.id
        if not self.is_online(partner_id):
            now = time.time()
            self._open_pings[partner_id] = [t for t in self._open_pings[partner_id] if now - t < 86400] + [now]
        return result.match.id, partner_id

    async def _open_candidates(
        self, session: AsyncSession, user: User, language: str | None, *, online_only: bool
    ) -> list[int]:
        """People who are not searching, best first. Online people always rank above
        offline ones; offline people are limited by the daily ping cap."""
        now = time.time()
        cap = self._settings.open_chat_daily_cap
        exclude = {user.id}
        last = await chat_repo.get_last_match(session, user.id)
        if last is not None and last.end_reason == EndReason.NEXT.value:
            prev = last.partner_of(user.id)
            if prev is not None:
                exclude.add(prev)
        if online_only:
            online = {uid for uid in self.online_ids() if uid not in exclude and self.is_online(uid)}
            if not online:
                return []
            people = await chat_repo.list_open_candidates(
                session, user.id, exclude, utcnow(), utcnow() - timedelta(days=3650), only_ids=online
            )
        else:
            people = await chat_repo.list_open_candidates(
                session, user.id, exclude, utcnow(), utcnow() - timedelta(days=OPEN_ACTIVE_DAYS)
            )
        if not people:
            return []
        ids = [p.id for p in people]
        profiles = await profile_service.profiles_for(session, ids + [user.id])
        counts = await chat_repo.active_counts(session, ids)
        mine = set(profile_service.interests_of(profiles.get(user.id)))
        my_filters = self._filters.get(user.id) or {}
        scored = []
        for p in people:
            prof = profiles.get(p.id)
            if any(my_filters.get(k) is not None and (prof is None or getattr(prof, k) != my_filters[k])
                   for k in FILTER_KEYS):
                continue
            if counts.get(p.id, 0) >= chat_service.chat_limit(self._settings, p):
                continue
            online = self.is_online(p.id)
            if online_only and not online:
                continue
            if online:
                score = 1000.0 - 60 * counts.get(p.id, 0)  # people free to talk first
            else:
                pings = [t for t in self._open_pings.get(p.id, []) if now - t < 86400]
                if len(pings) >= cap or (pings and now - pings[-1] < OPEN_PING_GAP):
                    continue
                hours = max(0.0, (utcnow() - p.last_active_at).total_seconds() / 3600)
                score = max(0.0, 400 - hours * 2) - 40 * counts.get(p.id, 0)
            if language and p.language == language:
                score += 300
            score += 25 * len(mine & set(profile_service.interests_of(prof)))
            score += random.uniform(0, 40)  # spread chats over many people
            scored.append((score, p.id))
        scored.sort(reverse=True)
        return [uid for _, uid in scored]

    def _waiting_count(self, user_id: int) -> int:
        return sum(1 for uid in self._queued if uid != user_id)

    def _ranker(self, user_id: int, language: str | None, online_only: bool = False):
        """Order waiting people for `user_id`: both sides' filters must fit; then online first,
        same language (Premium option), common interests, Premium priority, longest wait.

        ``online_only``: someone online is free to talk, so people searching with the app
        closed are skipped this time (they stay in the queue)."""
        from sqlalchemy import select

        my_filters = self._filters.get(user_id) or {}

        def fits(filters: dict, profile) -> bool:
            for key in FILTER_KEYS:
                want = filters.get(key)
                if want is not None and (profile is None or getattr(profile, key) != want):
                    return False
            return True

        async def rank(session: AsyncSession, entries) -> list[int]:
            ids = [e.user_id for e in entries]
            profiles = await profile_service.profiles_for(session, ids + [user_id])
            users = {u.id: u for u in (await session.execute(select(User).where(User.id.in_(ids)))).scalars()}
            me = profiles.get(user_id)
            my_interests = set(profile_service.interests_of(me))
            now = utcnow()
            scored = []
            for e in entries:
                cand = users.get(e.user_id)
                prof = profiles.get(e.user_id)
                if cand is None or not fits(my_filters, prof) or not fits(self._filters.get(e.user_id) or {}, me):
                    continue
                online = self.is_online(e.user_id)
                if online_only and not online:
                    continue
                score = 1000.0 if online else 0.0
                if language and cand.language == language:
                    score += 300
                score += 25 * len(my_interests & set(profile_service.interests_of(prof)))
                score += plans.of(self._settings, cand).search_bonus  # v17: higher tiers first
                created = e.created_at
                if created is not None:
                    score += min(50.0, max(0.0, (now - created).total_seconds()) / 6)
                scored.append((score, -e.id, e.user_id))
            scored.sort(reverse=True)
            return [uid for _, _, uid in scored]

        return rank

    def _spawn_search_alert(self, user_id: int) -> None:
        """Nobody else is online and searching: ping people who asked for it (bot message)."""
        if self.notifier is None:
            return
        if any(uid != user_id and self.is_online(uid) for uid in self._queued):
            return
        now = time.time()
        if now - self._last_alert_wave < SEARCH_ALERT_GLOBAL_GAP:
            return
        self._last_alert_wave = now
        cooldown = self._settings.search_alert_cooldown_minutes * 60

        async def run() -> None:
            try:
                busy = set(self._conns) | {user_id}
                async with self._sf() as session:
                    ids = await profile_service.alert_candidates(session, busy)
                for uid in ids:
                    if time.time() - self._alerted.get(uid, 0) < cooldown:
                        continue
                    self._alerted[uid] = time.time()
                    self.notifier.user(uid, "notify_someone_searching", kind="matches")
            except Exception:
                logger.exception("search alert failed")

        self._spawn(run())

    def _spawn(self, coro) -> asyncio.Task:
        task = asyncio.create_task(coro)
        self._background.add(task)
        task.add_done_callback(self._background.discard)
        return task

    async def _card(self, session: AsyncSession, partner_id: int, viewer_id: int) -> dict | None:
        partner = await user_repo.get_by_id(session, partner_id)
        if partner is None:
            return None
        profiles = await profile_service.profiles_for(session, [partner_id, viewer_id])
        mine = profile_service.interests_of(profiles.get(viewer_id))
        card = profile_service.public_card(profiles.get(partner_id), partner, mine)
        prefs = await self._prefs_for(partner_id, session)
        card["premium"] = bool(prefs and prefs.active(prefs.badge))
        if card["premium"]:
            card["tier"] = prefs.tier_now()  # v17: the tier badge (Plus ... VIP+)
        card["friend"] = await profile_service.is_friend(session, partner_id, viewer_id)
        if not card.get("incognito"):
            card["has_story"] = partner_id in await media_service.users_with_stories(session, [partner_id])
        return card

    async def _send_matched(self, user_id: int, match_id: int, partner_id: int,
                            open_room: bool = True, incoming: bool = False) -> None:
        """`open_room`: the client switches to this chat (the person asked for it);
        otherwise it only appears in their chat list (someone started a chat with them)."""
        async with self._sf() as session:
            entry = await self._chat_entry(session, user_id, match_id, partner_id)
        await self.send(user_id, {"type": "matched", **entry, "open": open_room, "incoming": incoming})

    async def _direct(self, user_id: int, data: dict) -> None:
        """Start a chat with a mutual dating match (identified by public profile id)."""
        from app.services import dating_service
        from app.services.errors import ServiceError

        profile_id = data.get("profile_id")
        if not isinstance(profile_id, int):
            return
        async with self._sf() as session:
            user = await user_repo.get_by_id(session, user_id)
            if user is None:
                return
            try:
                target = await dating_service.get_match_profile(session, user, profile_id)
            except ServiceError:
                await self.send(user_id, {"type": "direct_failed", "reason": "not_match"})
                return
            me = await dating_service.get_profile(session, user_id)
            partner = await user_repo.get_by_id(session, target.user_id)
            if me is None or partner is None:
                await self.send(user_id, {"type": "direct_failed", "reason": "unavailable"})
                return
            status, match = await chat_service.start_direct(session, user, partner, self._settings)
            my_nick, partner_nick, partner_id = me.nickname, target.nickname, partner.id
        if match is None:
            await self.send(user_id, {"type": "direct_failed", "reason": status.value})
            return
        self._link(match.id, user_id, partner_id)
        self._labels[match.id] = {user_id: partner_nick, partner_id: my_nick}
        await self._send_matched(user_id, match.id, partner_id, open_room=True)
        if status is DirectStatus.MATCHED:
            await self._send_matched(partner_id, match.id, user_id, open_room=False, incoming=True)
            if not self.is_online(partner_id) and self.notifier is not None:
                import html

                self.notifier.user(partner_id, "notify_dating_chat", kind="matches", nickname=html.escape(my_nick))

    async def _cancel_search(self, user_id: int, data: dict | None = None) -> None:
        self._filters.pop(user_id, None)
        async with self._sf() as session:
            await chat_repo.remove_from_queue(session, user_id)
            await session.commit()
        self._queued.discard(user_id)
        await self.send(user_id, {"type": "idle"})

    # -------------------------------------------------------------- messages

    async def _message(self, user_id: int, data: dict) -> None:
        pair = self._chat_of(user_id, data)
        client_id = str(data.get("client_id", ""))[:64]
        if pair is None:
            await self.send(user_id, {"type": "error", "code": "not_in_chat", "client_id": client_id,
                                      "match_id": data.get("match_id")})
            return
        match_id, partner_id = pair

        payload: dict[str, Any] = {"type": "message", "match_id": match_id, "id": next(self._ids),
                                   "ts": int(time.time() * 1000)}
        kind = data.get("kind")
        if kind == "image":
            error = await self._build_image(user_id, data, payload)
        elif kind == "voice":
            error = await self._build_voice(user_id, data, payload)
        elif kind == "sticker":
            error = await self._build_sticker(user_id, data, payload)
        else:
            error = self._build_text(data, payload)
            if error == "empty":
                return

        if error:
            await self.send(user_id, {"type": "error", "code": error, "client_id": client_id, "match_id": match_id})
            return

        reply = data.get("reply")
        reply_owner = None
        if isinstance(reply, dict) and isinstance(reply.get("id"), int) and not isinstance(reply.get("id"), bool):
            known = await self._known(match_id, reply["id"])
            if known is not None:
                reply_owner = known[0]
                payload["reply"] = {
                    "id": reply["id"],
                    "text": str(reply.get("text", ""))[:MAX_REPLY_PREVIEW],
                    "mine": reply_owner == partner_id,  # from the receiver's point of view
                }
        media = payload.pop("_media", None)
        self._remember(match_id, payload["id"], user_id)
        async with self._sf() as session:
            if not payload.get("once"):
                # v9: kept for the chat history (1 day, Premium 5 days); view-once photos never.
                try:
                    await chat_history_service.store(
                        session, message_id=payload["id"], match_id=match_id, sender_id=user_id,
                        kind=payload.get("kind", "text"), text=payload.get("text", ""), media=media,
                        duration=payload.get("duration"), spoiler=bool(payload.get("spoiler")),
                        reply={"id": payload["reply"]["id"], "text": payload["reply"]["text"], "sender_id": reply_owner}
                        if payload.get("reply") else None,
                    )
                except Exception:
                    await session.rollback()
                    logger.exception("could not store chat message in match id=%s", match_id)
        delivered = await self.send(partner_id, payload, buffer=True)
        ack = {"type": "ack", "match_id": match_id, "client_id": client_id, "id": payload["id"], "ts": payload["ts"]}
        if payload.get("kind") == "voice":
            ack["audio"] = payload["audio"]  # the transcoded file, so both sides play the same
        if payload.get("kind") == "image" and not payload.get("once"):
            ack["image"] = payload["image"]  # v9: the stored copy (the phone drops its big local one)
        await self.send(user_id, ack)
        if self._watchers.get(match_id):
            await self._mirror(match_id, user_id, payload)
        async with self._sf() as session:
            await chat_service.register_message(session, match_id, user_id)
            await self._count_streak(session, user_id, partner_id, match_id)
        if not delivered:
            await self._ping_offline(partner_id, match_id, user_id, payload)

    async def _count_streak(self, session: AsyncSession, user_id: int, partner_id: int, match_id: int) -> None:
        """v8 🔥: the first message of the day from each side counts; both sides -> streak +1."""
        if not self._settings.chat_streaks:
            return
        today = tashkent_date(utcnow())
        if self._streak_day != today:
            self._streak_day = today
            self._streak_seen.clear()
        key = (user_id, partner_id)
        if key in self._streak_seen:
            return
        try:
            change = await streak_service.record_message(session, user_id, partner_id)
        except Exception:
            logger.exception("streak update failed for %s -> %s", user_id, partner_id)
            return
        self._streak_seen.add(key)
        if change is None or not change.grew:
            return
        event = {"type": "streak", "match_id": match_id, **change.view, "grew": True, "reward": change.reward,
                 "celebrate": streak_service.celebrate(change.view["n"])}
        await self.send(user_id, event)
        await self.send(partner_id, event)

    def _build_text(self, data: dict, payload: dict) -> str | None:
        text = str(data.get("text", "")).strip()
        if not text:
            return "empty"
        if len(text) > MAX_TEXT:
            return "too_long"
        if self._settings.chat_block_links and contains_link(text):
            return "links_blocked"
        payload.update(kind="text", text=text)
        if data.get("spoiler") is True:
            payload["spoiler"] = True  # blurred until the receiver taps it
        return None

    async def _build_image(self, user_id: int, data: dict, payload: dict) -> str | None:
        raw = data.get("image")
        caption = str(data.get("caption", "")).strip()
        if not isinstance(raw, str) or len(raw) > MAX_IMAGE_BYTES * 4 // 3 + 16:
            return "image_too_large"
        try:
            blob = base64.b64decode(raw, validate=True)
        except (binascii.Error, ValueError):
            blob = b""
        mime = detect_image(blob) if blob else None
        if mime is None:
            return "image_failed"
        if len(blob) > MAX_IMAGE_BYTES:
            return "image_too_large"
        if len(caption) > MAX_CAPTION:
            return "too_long"
        if caption and self._settings.chat_block_links and contains_link(caption):
            return "links_blocked"
        if data.get("once") is True:
            if not await self._is_premium(user_id):
                return "premium_required"  # view-once photos are a Premium perk
            # View-once photos are never stored: they travel inline and are gone after one look.
            payload.update(kind="image", image=f"data:{mime};base64,{raw}", text=caption, once=True)
            return None
        # v9: the photo is re-encoded (EXIF / GPS removed) and kept as a file for the chat history;
        # the chat carries its URL, so phones no longer drop old photos to save space.
        try:
            name = await asyncio.to_thread(chat_history_service.save_image, self._settings, raw)
        except ServiceError as exc:
            return exc.code if exc.code in ("image_too_large", "image_failed") else "image_failed"
        payload.update(kind="image", image=chat_history_service.media_url(name), text=caption, _media=name)
        return None

    async def _build_sticker(self, user_id: int, data: dict, payload: dict) -> str | None:
        """v17 sticker: "<pack>.<n>"; the pack must be free, in the person's tier or bought."""
        from app.services import shop_service

        parsed = stickers.parse(data.get("sticker") or data.get("text"))  # the app sends the code as text
        if parsed is None:
            return "invalid"
        async with self._sf() as session:
            user = await user_repo.get_by_id(session, user_id)
            owned = await shop_service.owned_packs(session, user_id) if stickers.PACKS[parsed[0]][0] == "stars" else set()
        if user is None or not stickers.can_use(user, parsed[0], owned, self._settings):
            return "sticker_locked"
        payload.update(kind="sticker", text=f"{parsed[0]}.{parsed[1]}")
        return None

    async def _voice_limit(self, user_id: int) -> int:
        prefs = await self._prefs_for(user_id)
        tier = prefs.tier_now() if prefs is not None else plans.FREE
        return plans.perks(self._settings, tier).voice_seconds  # v17: by tier

    async def _build_voice(self, user_id: int, data: dict, payload: dict) -> str | None:
        """v6 voice message: a short recording, checked and re-encoded to MP3 when possible."""
        max_seconds = await self._voice_limit(user_id)
        duration = data.get("duration")
        if not isinstance(duration, (int, float)) or isinstance(duration, bool) or duration <= 0:
            return "voice_failed"
        if duration > max_seconds + 1:
            return "voice_too_long"
        max_bytes = int(max_seconds * VOICE_BYTES_PER_SECOND) + 64 * 1024
        raw = data.get("audio")
        if not isinstance(raw, str) or len(raw) > max_bytes * 4 // 3 + 16:
            return "voice_too_long"
        try:
            blob = base64.b64decode(raw, validate=True)
        except (binascii.Error, ValueError):
            return "voice_failed"
        mime = detect_audio(blob) if blob else None
        if mime is None or len(blob) > max_bytes:
            return "voice_failed"
        if mime != "audio/mpeg":
            mp3 = await transcode_to_mp3(blob)
            if mp3:
                blob, mime = mp3, "audio/mpeg"
        name = await asyncio.to_thread(chat_history_service.save_audio, self._settings, blob, mime)
        audio = chat_history_service.media_url(name) if name else f"data:{mime};base64,{base64.b64encode(blob).decode()}"
        payload.update(kind="voice", audio=audio, duration=round(float(duration), 1), _media=name)
        return None

    async def _ping_offline(self, partner_id: int, match_id: int, sender_id: int, payload: dict) -> None:
        """The partner's app is closed: tell them in the bot chat (at most once per few minutes per chat)."""
        if self.notifier is None:
            return
        now = time.time()
        key = (partner_id, match_id)
        if now - self._pinged.get(key, 0) < MESSAGE_PING_GAP:
            return
        self._pinged[key] = now
        import html

        name = self._labels.get(match_id, {}).get(partner_id)
        if self._staff.get(match_id) == sender_id:
            name = "🛡 KIUT"
        if not name:
            async with self._sf() as session:
                prof = await profile_service.get_profile(session, sender_id)
                hidden = prof is not None and prof.incognito and await self._is_premium(sender_id)
                name = prof.nickname if prof is not None and prof.nickname and not hidden else "🎭"
        kind = payload.get("kind")
        if kind == "sticker":
            payload = {**payload, "text": stickers.emoji_of(payload.get("text", ""))}
            kind = "text"
        if kind == "image":
            self.notifier.user(partner_id, "notify_chat_photo", kind="matches", name=html.escape(name))
        elif kind == "voice":
            self.notifier.user(partner_id, "notify_chat_voice", kind="matches", name=html.escape(name))
        else:
            text = "••••••" if payload.get("spoiler") else payload.get("text", "")
            preview = text if len(text) <= 90 else text[:88] + "…"
            self.notifier.user(partner_id, "notify_chat_message", kind="matches",
                               name=html.escape(name), preview=html.escape(preview))

    async def _typing(self, user_id: int, data: dict | None = None) -> None:
        pair = self._chat_of(user_id, data or {})
        if pair is None:
            return
        match_id, partner_id = pair
        now = time.monotonic()
        if now - self._last_typing.get((user_id, match_id), 0) < TYPING_INTERVAL:
            return
        self._last_typing[(user_id, match_id)] = now
        if self._watchers.get(match_id):
            await self._tell_watchers(match_id, self._watchers[match_id],
                                      {"type": "admin_watch_typing", "match_id": match_id, "sender_id": user_id})
        prefs = await self._prefs_for(user_id)
        if prefs is not None and prefs.active(prefs.hide_typing):
            return  # Premium: invisible typing
        await self.send(partner_id, {"type": "typing", "match_id": match_id})

    async def _read(self, user_id: int, data: dict) -> None:
        pair = self._chat_of(user_id, data)
        message_id = data.get("id")
        if pair is None or not isinstance(message_id, int):
            return
        prefs = await self._prefs_for(user_id)
        if prefs is not None and prefs.active(prefs.hide_read):
            return  # Premium: invisible reading (no "read" ticks for the partner)
        await self.send(pair[1], {"type": "read", "match_id": pair[0], "id": message_id}, buffer=True)

    # ------------------------------------------------------- chat extras

    def _remember(self, match_id: int, message_id: int, sender_id: int) -> None:
        msgs = self._msgs[match_id]
        msgs[message_id] = (sender_id, time.time())
        if len(msgs) > 500:  # keep memory bounded in very long chats
            for old in sorted(msgs)[:100]:
                msgs.pop(old, None)

    async def _known(self, match_id: int, message_id: int) -> tuple[int, float] | None:
        """(sender id, unix time) of a message of this chat: from memory, else (v9) from the
        stored history - so replies / reactions / edits keep working after a restart."""
        entry = self._msgs.get(match_id, {}).get(message_id)
        if entry is not None:
            return entry
        async with self._sf() as session:
            row = await chat_history_service.get(session, match_id, message_id)
        if row is None or row.sender_id is None:
            return None
        at = row.created_at if row.created_at.tzinfo else row.created_at.replace(tzinfo=timezone.utc)
        return row.sender_id, at.timestamp()

    async def _own_message(self, user_id: int, data: dict, window: float) -> tuple[int, int, int] | None:
        """(match_id, partner_id, message_id) if `data["id"]` is the user's own recent message."""
        pair = self._chat_of(user_id, data)
        message_id = data.get("id")
        if pair is None or not isinstance(message_id, int) or isinstance(message_id, bool):
            return None
        match_id, partner_id = pair
        entry = await self._known(match_id, message_id)
        if entry is None or entry[0] != user_id or time.time() - entry[1] > window:
            return None
        return match_id, partner_id, message_id

    async def _react(self, user_id: int, data: dict) -> None:
        pair = self._chat_of(user_id, data)
        message_id = data.get("id")
        emoji = data.get("emoji")
        if pair is None or not isinstance(message_id, int) or (emoji is not None and emoji not in REACTIONS):
            return
        match_id, partner_id = pair
        if await self._known(match_id, message_id) is None:
            return
        async with self._sf() as session:
            await chat_history_service.react(session, match_id, message_id, user_id, emoji)
        base = {"type": "react", "match_id": match_id, "id": message_id, "emoji": emoji}
        await self.send(partner_id, {**base, "by": "partner"}, buffer=True)
        await self.send(user_id, {**base, "by": "you"})

    async def _unsend(self, user_id: int, data: dict) -> None:
        ids = data.get("ids")
        if isinstance(ids, list):
            # v10.5: several selected messages at once (each one checked on its own)
            done = 0
            for message_id in ids[:100]:
                done += await self._unsend_one(user_id, {**data, "id": message_id})
            if not done:
                await self.send(user_id, {"type": "error", "code": "cannot_unsend"})
            return
        if not await self._unsend_one(user_id, data):
            await self.send(user_id, {"type": "error", "code": "cannot_unsend"})

    async def _unsend_one(self, user_id: int, data: dict) -> bool:
        own = await self._own_message(user_id, data, UNSEND_WINDOW)
        if own is None:
            return False
        match_id, partner_id, message_id = own
        self._msgs[match_id].pop(message_id, None)
        async with self._sf() as session:
            await chat_history_service.remove(session, self._settings, match_id, message_id)
        pending = self._pending.get(partner_id)
        if pending:  # not delivered yet: drop it from the buffer too
            self._pending[partner_id] = [p for p in pending if not (p.get("id") == message_id and p.get("type") == "message")]
        await self.send(partner_id, {"type": "unsend", "match_id": match_id, "id": message_id}, buffer=True)
        await self.send(user_id, {"type": "unsent", "match_id": match_id, "id": message_id})
        return True

    async def _edit(self, user_id: int, data: dict) -> None:
        """v6: everyone can fix a message for 15 minutes; Premium for 48 hours."""
        window = PREMIUM_EDIT_WINDOW if await self._is_premium(user_id) else EDIT_WINDOW
        own = await self._own_message(user_id, data, window)
        text = str(data.get("text", "")).strip()
        if own is None or not text:
            code = "cannot_edit"
            if own is None and not await self._is_premium(user_id) and await self._own_message(user_id, data, PREMIUM_EDIT_WINDOW):
                code = "edit_window"  # too old for the free plan, Premium could still edit it
            await self.send(user_id, {"type": "error", "code": code})
            return
        if len(text) > MAX_TEXT:
            await self.send(user_id, {"type": "error", "code": "too_long"})
            return
        if self._settings.chat_block_links and contains_link(text):
            await self.send(user_id, {"type": "error", "code": "links_blocked"})
            return
        match_id, partner_id, message_id = own
        async with self._sf() as session:
            await chat_history_service.edit(session, match_id, message_id, text)
        pending = self._pending.get(partner_id)
        if pending:  # still waiting for the partner: fix the buffered copy as well
            for p in pending:
                if p.get("type") == "message" and p.get("id") == message_id and p.get("kind") == "text":
                    p["text"] = text
        await self.send(partner_id, {"type": "edit", "match_id": match_id, "id": message_id, "text": text}, buffer=True)
        await self.send(user_id, {"type": "edited", "match_id": match_id, "id": message_id, "text": text})

    async def _shared_event(self, user_id: int, data: dict, payload: dict) -> int | None:
        """Send an event both people see in the chat (games, icebreakers). Returns the event id."""
        pair = self._chat_of(user_id, data)
        if pair is None:
            return None
        match_id, partner_id = pair
        event_id = next(self._ids)
        base = {**payload, "match_id": match_id, "id": event_id, "ts": int(time.time() * 1000)}
        self._remember(match_id, event_id, user_id)
        await self.send(partner_id, {**base, "by": "partner"}, buffer=True)
        await self.send(user_id, {**base, "by": "you"})
        return event_id

    async def _wyr_vote(self, user_id: int, data: dict) -> None:
        """Answer a "would you rather" card; both people see each other's pick."""
        pair = self._chat_of(user_id, data)
        event_id, pick = data.get("id"), data.get("pick")
        if pair is None or not isinstance(event_id, int) or pick not in ("a", "b"):
            return
        match_id, partner_id = pair
        if event_id not in self._wyr.get(match_id, ()):
            # v9: tell the person (the card is from before a server restart) instead of silence
            await self.send(user_id, {"type": "duo", "match_id": match_id, "id": event_id, "state": "expired"})
            return
        base = {"type": "wyr_vote", "match_id": match_id, "id": event_id, "pick": pick}
        await self.send(partner_id, {**base, "by": "partner"}, buffer=True)
        await self.send(user_id, {**base, "by": "you"})

    async def _pin(self, user_id: int, data: dict) -> None:
        """Pin one message for both people (id null = unpin)."""
        pair = self._chat_of(user_id, data)
        if pair is None:
            return
        match_id, partner_id = pair
        message_id = data.get("id")
        if message_id is not None and (not isinstance(message_id, int) or await self._known(match_id, message_id) is None):
            return
        preview = str(data.get("text", ""))[:MAX_REPLY_PREVIEW] if message_id is not None else ""
        base = {"type": "pin", "match_id": match_id, "id": message_id, "text": preview}
        await self.send(partner_id, {**base, "by": "partner"}, buffer=True)
        await self.send(user_id, {**base, "by": "you"})

    async def _burst(self, user_id: int, data: dict) -> None:
        """Premium super reaction: a full-screen emoji burst on both screens."""
        pair = self._chat_of(user_id, data)
        emoji = data.get("emoji")
        if pair is None or emoji not in BURSTS:
            return
        if not await self._is_premium(user_id):
            await self.send(user_id, {"type": "error", "code": "premium_required"})
            return
        now = time.monotonic()
        if now - self._last_burst.get(user_id, 0) < BURST_INTERVAL:
            return
        self._last_burst[user_id] = now
        match_id, partner_id = pair
        await self.send(partner_id, {"type": "burst", "match_id": match_id, "emoji": emoji, "by": "partner"})
        await self.send(user_id, {"type": "burst", "match_id": match_id, "emoji": emoji, "by": "you"})

    def _draw(self, match_id: int, game: str, size: int, start: int = 1) -> int:
        """v9: the next card of a game in this chat - shuffled, no repeats until every card
        was shown (before, random picks repeated the same question again and again)."""
        key = (match_id, game)
        deck = self._decks.get(key)
        if not deck:
            deck = list(range(start, start + size))
            random.shuffle(deck)
            self._decks[key] = deck
        return deck.pop()

    async def _duo_start(self, user_id: int, data: dict, game: str) -> None:
        pair = self._chat_of(user_id, data)
        if pair is None:
            return
        match_id = pair[0]
        value = self._draw(match_id, game, DUO_GAMES[game])
        event_id = await self._shared_event(user_id, data, {"type": "game", "game": game, "value": value, "state": "open"})
        if event_id is None:
            return
        self._duo[event_id] = {"match": match_id, "game": game, "value": value, "starter": user_id, "picks": {}}
        mine = [e for e, d in self._duo.items() if d["match"] == match_id]
        if len(mine) > MAX_DUO_PER_CHAT:
            for old in sorted(mine)[: len(mine) - MAX_DUO_PER_CHAT]:
                self._duo.pop(old, None)

    async def _duo_pick(self, user_id: int, data: dict) -> None:
        """A secret answer to a duo card; both answers open when both have picked."""
        pair = self._chat_of(user_id, data)
        event_id, pick = data.get("id"), data.get("pick")
        if pair is None or not isinstance(event_id, int) or isinstance(event_id, bool):
            return
        match_id, partner_id = pair
        duo = self._duo.get(event_id)
        if duo is None or duo["match"] != match_id:
            # e.g. the server restarted since the card was drawn
            await self.send(user_id, {"type": "duo", "match_id": match_id, "id": event_id, "state": "expired"})
            return
        if pick not in DUO_PICKS[duo["game"]] or user_id in duo["picks"]:
            return
        duo["picks"][user_id] = pick
        if partner_id not in duo["picks"]:
            await self.send(user_id, {"type": "duo", "match_id": match_id, "id": event_id, "state": "picked", "by": "you", "pick": pick})
            await self.send(partner_id, {"type": "duo", "match_id": match_id, "id": event_id, "state": "picked", "by": "partner"},
                            buffer=True)
            return
        self._duo.pop(event_id, None)
        picks = duo["picks"]
        game = duo["game"]
        for viewer, other in ((user_id, partner_id), (partner_id, user_id)):
            mine, theirs = picks[viewer], picks[other]
            event: dict[str, Any] = {"type": "duo", "match_id": match_id, "id": event_id, "state": "reveal",
                                     "you": mine, "partner": theirs}
            if game == "who":
                # "me"/"you" are relative: turn both picks into "you" / "partner" as this viewer sees them
                target_mine = viewer if mine == "me" else other
                target_theirs = other if theirs == "me" else viewer
                event["you_think"] = "you" if target_mine == viewer else "partner"
                event["partner_thinks"] = "you" if target_theirs == viewer else "partner"
                event["same"] = target_mine == target_theirs
            elif game == "guess":
                truth = picks[duo["starter"]]
                guess = picks[other if viewer == duo["starter"] else viewer]
                event["starter"] = "you" if viewer == duo["starter"] else "partner"
                event["same"] = guess == truth
            elif game == "quiz":
                correct = QUIZ_ANSWERS[duo["value"] - 1]
                event["correct"] = correct
                event["same"] = mine == theirs
                event["you_right"] = mine == correct
                event["partner_right"] = theirs == correct
            else:
                event["same"] = mine == theirs
            await self.send(viewer, event, buffer=True)

    # ------------------------------------------------- v9 fun two-player board games

    async def _board_start(self, user_id: int, data: dict, game: str) -> None:
        pair = self._chat_of(user_id, data)
        if pair is None:
            return
        match_id, partner_id = pair
        stake = data.get("stake")
        if stake is not None:
            # v17 points stake: the starter pays now; the game waits for the partner to accept.
            if (not isinstance(stake, int) or isinstance(stake, bool) or not STAKE_MIN <= stake <= STAKE_MAX
                    or game not in STAKE_GAMES or (game == "memory" and data.get("mode") == "coop")
                    or self._staff.get(match_id) is not None):
                await self.send(user_id, {"type": "error", "code": "stake_invalid", "match_id": match_id})
                return
            if not await self._take_points(user_id, stake):
                await self.send(user_id, {"type": "error", "code": "not_enough_points", "match_id": match_id})
                return
        payload: dict[str, Any] = {"type": "game", "game": game, "state": "open"}
        if stake is not None:
            payload["stake"] = stake
        state: dict[str, Any] = {"match": match_id, "game": game, "players": (user_id, partner_id), "turn": user_id,
                                 "result": None, "moves": 0}
        if game == "ttt":
            state["cells"] = [None] * 9
        elif game == "c4":
            state["cells"] = [None] * (C4_COLS * C4_ROWS)  # row-major, row 0 = top
        elif game == "numduel":
            state.update(secret=random.randint(1, NUMDUEL_MAX), lo=1, hi=NUMDUEL_MAX, last=None)
            payload["max"] = NUMDUEL_MAX
        elif game == "react":
            state.update(go_at=None, turn=None)
        elif game == "memory":
            mode = data.get("mode") if data.get("mode") in MEMORY_MODES else "duel"
            theme = data.get("theme") if data.get("theme") in MEMORY_THEMES else random.choice(tuple(MEMORY_THEMES))
            cards = random.sample(MEMORY_THEMES[theme], MEMORY_PAIRS) * 2
            random.shuffle(cards)
            state.update(mode=mode, theme=theme, deck=cards, found=[None] * len(cards), open=[],
                         scores={user_id: 0, partner_id: 0}, attempts=0, busy=False)
            payload.update(mode=mode, theme=theme, size=len(cards))
        event_id = await self._shared_event(user_id, data, payload)
        if event_id is None:
            if stake is not None:
                await self._give_points({user_id: stake})
            return
        if stake is not None:
            state.update(stake=stake, accepted=False, turn=None, starter_turn=state["turn"])
            from app.database.models import GameStake

            async with self._sf() as session:
                session.add(GameStake(event_id=event_id, match_id=match_id, game=game, starter_id=user_id,
                                      partner_id=partner_id, amount=stake))
                await session.commit()
            self._spawn(self._stake_timeout(event_id))
            await self._send_points(user_id)
        self._boards[event_id] = state
        mine = [e for e, d in self._boards.items() if d["match"] == match_id and not d.get("stake")]
        if len(mine) > MAX_DUO_PER_CHAT:
            for old in sorted(mine)[: len(mine) - MAX_DUO_PER_CHAT]:
                self._boards.pop(old, None)
        if game == "react" and stake is None:
            self._spawn(self._react_go(event_id))

    def _board_view(self, event_id: int, state: dict, viewer: int) -> dict[str, Any]:
        """The board as one player sees it: cells "you" / "partner" / None, whose turn, result."""
        view: dict[str, Any] = {"type": "board", "match_id": state["match"], "id": event_id, "game": state["game"],
                                "moves": state["moves"]}
        if state.get("stake"):
            view["stake"] = state["stake"]
            view["accepted"] = bool(state.get("accepted"))
            view["starter"] = "you" if state["players"][0] == viewer else "partner"
            if state.get("payout") is not None:
                view["payout"] = state["payout"].get(viewer, 0)
        if "cells" in state:
            view["cells"] = [None if c is None else ("you" if c == viewer else "partner") for c in state["cells"]]
        if state["turn"] is not None:
            view["turn"] = "you" if state["turn"] == viewer else "partner"
        result = state["result"]
        if result is not None:
            if result in ("team", "declined", "expired"):  # memory "together" / a stake not taken
                view["result"] = result
            else:
                view["result"] = "draw" if result == "draw" else ("win" if result == viewer else "lose")
            if state.get("line"):
                view["line"] = state["line"]
            if state["game"] == "numduel":
                view["secret"] = state["secret"]
            if state.get("reason"):
                view["reason"] = state["reason"]
        if state["game"] == "numduel":
            view.update(lo=state["lo"], hi=state["hi"])
            if state["last"] is not None:
                by, value, hint = state["last"]
                view["last"] = {"by": "you" if by == viewer else "partner", "value": value, "hint": hint}
        if state["game"] == "react":
            view["state"] = "go" if state["go_at"] is not None and result is None else ("done" if result is not None else "wait")
            if state.get("ms") is not None:
                view["ms"] = state["ms"]
        if state["game"] == "memory":
            other = next(p for p in state["players"] if p != viewer)

            def card(i: int) -> dict | None:
                owner = state["found"][i]
                if owner is not None:
                    by = "team" if owner == "team" else ("you" if owner == viewer else "partner")
                    return {"e": state["deck"][i], "by": by}
                if i in state["open"]:
                    return {"e": state["deck"][i], "open": True}
                return None  # face down: the picture never leaves the server

            view.update(
                mode=state["mode"], theme=state["theme"], cards=[card(i) for i in range(len(state["deck"]))],
                scores={"you": state["scores"].get(viewer, 0), "partner": state["scores"].get(other, 0)},
                pairs=sum(1 for f in state["found"] if f is not None) // 2, total=len(state["deck"]) // 2,
                attempts=state["attempts"], busy=state["busy"],
            )
        return view

    async def _board_send(self, event_id: int, state: dict) -> None:
        if state["result"] is not None and state.get("stake") and not state.get("settled"):
            await self._settle_stake(event_id, state)
        for viewer in state["players"]:
            await self.send(viewer, self._board_view(event_id, state, viewer), buffer=True)

    @staticmethod
    def _c4_line(cells: list, idx: int, who: int) -> list[int] | None:
        row, col = divmod(idx, C4_COLS)
        for dr, dc in ((0, 1), (1, 0), (1, 1), (1, -1)):
            line = [idx]
            for sign in (1, -1):
                r, c = row + dr * sign, col + dc * sign
                while 0 <= r < C4_ROWS and 0 <= c < C4_COLS and cells[r * C4_COLS + c] == who:
                    line.append(r * C4_COLS + c)
                    r, c = r + dr * sign, c + dc * sign
            if len(line) >= 4:
                return sorted(line)
        return None

    async def _board_move(self, user_id: int, data: dict) -> None:
        pair = self._chat_of(user_id, data)
        event_id = data.get("id")
        if pair is None or not isinstance(event_id, int) or isinstance(event_id, bool):
            return
        match_id, partner_id = pair
        state = self._boards.get(event_id)
        if state is None or state["match"] != match_id:
            await self.send(user_id, {"type": "board", "match_id": match_id, "id": event_id, "state": "expired"})
            return
        if state["result"] is not None:
            return
        if state.get("stake") and not state.get("accepted"):
            return  # v17: the stake is not accepted yet
        game = state["game"]
        if game == "react":
            await self._react_tap(event_id, state, user_id, partner_id)
            return
        if state["turn"] != user_id:
            return  # not your turn
        value = data.get("value")
        if not isinstance(value, int) or isinstance(value, bool):
            return
        if game == "memory":
            await self._memory_flip(event_id, state, user_id, partner_id, value)
            return
        if game == "ttt":
            if not 0 <= value < 9 or state["cells"][value] is not None:
                return
            state["cells"][value] = user_id
            line = next((list(ln) for ln in TTT_LINES if all(state["cells"][i] == user_id for i in ln)), None)
            if line:
                state.update(result=user_id, line=line)
            elif all(c is not None for c in state["cells"]):
                state["result"] = "draw"
        elif game == "c4":
            if not 0 <= value < C4_COLS:
                return
            cells = state["cells"]
            idx = next((r * C4_COLS + value for r in range(C4_ROWS - 1, -1, -1) if cells[r * C4_COLS + value] is None), None)
            if idx is None:
                return  # the column is full
            cells[idx] = user_id
            state["last_cell"] = idx
            line = self._c4_line(cells, idx, user_id)
            if line:
                state.update(result=user_id, line=line)
            elif all(c is not None for c in cells):
                state["result"] = "draw"
        elif game == "numduel":
            if not state["lo"] <= value <= state["hi"]:
                return
            secret = state["secret"]
            hint = "exact" if value == secret else ("higher" if secret > value else "lower")
            state["last"] = (user_id, value, hint)
            if hint == "exact":
                state["result"] = user_id
            elif hint == "higher":
                state["lo"] = value + 1
            else:
                state["hi"] = value - 1
        state["moves"] += 1
        state["turn"] = None if state["result"] is not None else partner_id
        await self._board_send(event_id, state)
        if state["result"] is not None:
            self._boards.pop(event_id, None)

    async def _memory_flip(self, event_id: int, state: dict, user_id: int, partner_id: int, index: int) -> None:
        """v10 memory: turn one card over. Two open cards: a pair stays, a miss turns back."""
        deck, found, opened = state["deck"], state["found"], state["open"]
        if state["busy"] or not 0 <= index < len(deck) or found[index] is not None or index in opened:
            return
        opened.append(index)
        state["moves"] += 1
        coop = state["mode"] == "coop"
        if len(opened) == 1:
            if coop:
                state["turn"] = partner_id  # together: the other one flips the second card
            await self._board_send(event_id, state)
            return
        a, b = opened
        state["attempts"] += 1
        if deck[a] == deck[b]:
            found[a] = found[b] = "team" if coop else user_id
            state["open"] = []
            if not coop:
                state["scores"][user_id] = state["scores"].get(user_id, 0) + 1
            if all(f is not None for f in found):
                if coop:
                    state["result"] = "team"
                else:
                    mine, theirs = state["scores"].get(user_id, 0), state["scores"].get(partner_id, 0)
                    state["result"] = "draw" if mine == theirs else (user_id if mine > theirs else partner_id)
                state["turn"] = None
            # duel: a pair earns one more go; coop: whoever found it starts the next pair
            await self._board_send(event_id, state)
            if state["result"] is not None:
                self._boards.pop(event_id, None)
            return
        # A miss: both cards stay face up for a moment so both people can remember them.
        state["busy"] = True
        state["next_turn"] = user_id if coop else partner_id
        await self._board_send(event_id, state)
        self._spawn(self._memory_hide(event_id))

    async def _memory_hide(self, event_id: int) -> None:
        await asyncio.sleep(MEMORY_PEEK)
        state = self._boards.get(event_id)
        if state is None or not state.get("busy"):
            return
        state["open"] = []
        state["busy"] = False
        state["turn"] = state.pop("next_turn", state["turn"])
        await self._board_send(event_id, state)

    async def _react_go(self, event_id: int) -> None:
        """Reaction duel: after a random pause both see "GO"; the first tap wins."""
        await asyncio.sleep(random.uniform(REACT_MIN_WAIT, REACT_MAX_WAIT))
        state = self._boards.get(event_id)
        if state is None or state["result"] is not None:
            return
        state["go_at"] = time.monotonic()
        await self._board_send(event_id, state)
        await asyncio.sleep(REACT_TIMEOUT)
        state = self._boards.get(event_id)
        if state is not None and state["result"] is None:
            state.update(result="draw", reason="timeout")
            await self._board_send(event_id, state)
            self._boards.pop(event_id, None)

    async def _react_tap(self, event_id: int, state: dict, user_id: int, partner_id: int) -> None:
        if state["go_at"] is None:
            state.update(result=partner_id, reason="early")  # tapped before GO: the other one wins
        else:
            state.update(result=user_id, reason="fast", ms=int((time.monotonic() - state["go_at"]) * 1000))
        state["moves"] += 1
        await self._board_send(event_id, state)
        self._boards.pop(event_id, None)

    # ------------------------------------------------------- v17 points stakes

    async def _take_points(self, user_id: int, amount: int) -> bool:
        from sqlalchemy import update

        async with self._sf() as session:
            result = await session.execute(
                update(User).where(User.id == user_id, User.points >= amount).values(points=User.points - amount))
            await session.commit()
        return bool(result.rowcount)

    async def _give_points(self, amounts: dict[int, int]) -> None:
        from sqlalchemy import update

        async with self._sf() as session:
            for uid, amount in amounts.items():
                if amount > 0:
                    await session.execute(update(User).where(User.id == uid).values(points=User.points + amount))
            await session.commit()
        for uid in amounts:
            await self._send_points(uid)

    async def _send_points(self, user_id: int) -> None:
        async with self._sf() as session:
            user = await user_repo.get_by_id(session, user_id)
        if user is not None:
            await self.send(user_id, {"type": "points", "points": user.points})

    async def _close_stake(self, event_id: int, status: str, winner: int | None = None) -> tuple | None:
        """Mark the stake row done once. -> (starter, partner, amount, was_active) or None if already done."""
        from sqlalchemy import select

        from app.database.models import STAKE_ACTIVE, STAKE_DONE, GameStake

        async with self._sf() as session:
            row = await session.scalar(select(GameStake).where(GameStake.event_id == event_id))
            if row is None or row.status == STAKE_DONE:
                return None
            was_active = row.status == STAKE_ACTIVE
            row.status, row.winner_id, row.settled_at = STAKE_DONE, winner, utcnow()
            await session.commit()
            return row.starter_id, row.partner_id, row.amount, was_active

    async def _settle_stake(self, event_id: int, state: dict) -> None:
        """The game is over: the winner takes both stakes; a draw / declined stake goes back."""
        state["settled"] = True
        result = state["result"]
        winner = result if isinstance(result, int) and not isinstance(result, bool) else None
        closed = await self._close_stake(event_id, "done", winner)
        if closed is None:
            state["payout"] = {}
            return
        starter, partner, amount, was_active = closed
        if winner is not None and was_active:
            payout = {winner: amount * 2}
        else:
            payout = {starter: amount, **({partner: amount} if was_active else {})}
        payout = {uid: n for uid, n in payout.items() if uid is not None}
        state["payout"] = payout
        await self._give_points(payout)

    async def _refund_stake(self, event_id: int) -> None:
        closed = await self._close_stake(event_id, "done")
        if closed is None:
            return
        starter, partner, amount, was_active = closed
        await self._give_points({uid: amount for uid in (starter, partner if was_active else None) if uid is not None})

    async def _forfeit_stakes(self, match_id: int, leaver_id: int) -> None:
        """Someone ends the chat mid-game: an accepted stake goes to the other player."""
        for event_id, state in list(self._boards.items()):
            if state["match"] != match_id or not state.get("stake") or state.get("settled"):
                continue
            if state.get("accepted") and state["result"] is None:
                other = next((p for p in state["players"] if p != leaver_id), None)
                state.update(result=other, reason="left", turn=None)
            elif state["result"] is None:
                state.update(result="declined", turn=None)
            await self._board_send(event_id, state)
            self._boards.pop(event_id, None)

    async def _refund_open_stakes(self, session: AsyncSession) -> int:
        from sqlalchemy import select

        from app.database.models import STAKE_DONE, GameStake

        rows = (await session.execute(select(GameStake).where(GameStake.status != STAKE_DONE))).scalars().all()
        for row in rows:
            await self._give_points({uid: row.amount for uid in
                                     (row.starter_id, row.partner_id if row.status == "active" else None) if uid})
            row.status, row.settled_at = STAKE_DONE, utcnow()
        await session.commit()
        return len(rows)

    async def _stake_timeout(self, event_id: int) -> None:
        await asyncio.sleep(STAKE_ANSWER_TTL)
        state = self._boards.get(event_id)
        if state is not None and state.get("stake") and not state.get("accepted") and state["result"] is None:
            state.update(result="expired", turn=None)
            await self._board_send(event_id, state)
            self._boards.pop(event_id, None)

    async def _stake_answer(self, user_id: int, data: dict) -> None:
        """The partner accepts (pays the same stake, the game starts) or declines (the starter's
        points go back)."""
        pair = self._chat_of(user_id, data)
        event_id = data.get("id")
        if pair is None or not isinstance(event_id, int) or isinstance(event_id, bool):
            return
        state = self._boards.get(event_id)
        if (state is None or state["match"] != pair[0] or not state.get("stake") or state.get("accepted")
                or state["result"] is not None or state["players"][1] != user_id):
            return
        if data.get("accept") is not True:
            state.update(result="declined", turn=None)
            await self._board_send(event_id, state)
            self._boards.pop(event_id, None)
            return
        if not await self._take_points(user_id, state["stake"]):
            await self.send(user_id, {"type": "error", "code": "not_enough_points", "match_id": pair[0]})
            return
        from sqlalchemy import update

        from app.database.models import STAKE_ACTIVE, STAKE_PENDING, GameStake

        async with self._sf() as session:
            await session.execute(update(GameStake).where(GameStake.event_id == event_id, GameStake.status == STAKE_PENDING)
                                  .values(status=STAKE_ACTIVE))
            await session.commit()
        state["accepted"] = True
        state["turn"] = state.pop("starter_turn", state["players"][0])
        await self._send_points(user_id)
        if state["game"] == "react":
            state["turn"] = None
            self._spawn(self._react_go(event_id))
        await self._board_send(event_id, state)

    async def _game(self, user_id: int, data: dict) -> None:
        pair = self._chat_of(user_id, data)
        game = data.get("game")
        if pair is None:
            return
        match_id, partner_id = pair
        if data.get("stake") is not None and game not in BOARD_GAMES:
            # v20.1: luck / talk games cannot be played for points - say so instead of starting a free game
            await self.send(user_id, {"type": "error", "code": "stake_invalid", "match_id": match_id})
            return
        if game in BOARD_GAMES:
            await self._board_start(user_id, data, game)
        elif game == "emoji":
            await self._shared_event(user_id, data, {"type": "game", "game": "emoji",
                                                     "value": self._draw(match_id, "emoji", EMOJI_RIDDLES)})
        elif game in DUO_GAMES:
            await self._duo_start(user_id, data, game)
        elif game == "closer":
            level = data.get("level")
            if not isinstance(level, int) or isinstance(level, bool) or not 1 <= level <= CLOSER_LEVELS:
                level = 1
            n = self._draw(match_id, f"closer{level}", CLOSER_PER_LEVEL, (level - 1) * CLOSER_PER_LEVEL + 1)
            await self._shared_event(user_id, data, {"type": "game", "game": "closer", "level": level, "value": n})
        elif game == "compliment":
            await self._shared_event(user_id, data, {"type": "game", "game": "compliment",
                                                     "value": self._draw(match_id, "compliment", COMPLIMENTS)})
        elif game == "dice":
            await self._shared_event(user_id, data, {"type": "game", "game": "dice", "value": random.randint(1, 6)})
        elif game == "coin":
            await self._shared_event(user_id, data, {"type": "game", "game": "coin", "value": random.choice(("heads", "tails"))})
        elif game == "number":
            await self._shared_event(user_id, data, {"type": "game", "game": "number", "value": random.randint(1, 100)})
        elif game == "tod":
            mode = data.get("mode")
            if mode not in ("truth", "dare"):
                mode = random.choice(("truth", "dare"))
            n = self._draw(match_id, "tod_" + mode, TRUTHS if mode == "truth" else DARES)
            await self._shared_event(user_id, data, {"type": "game", "game": "tod", "mode": mode, "value": n})
        elif game == "wyr":
            event_id = await self._shared_event(user_id, data, {"type": "game", "game": "wyr", "value": self._draw(match_id, "wyr", WYR)})
            if event_id is not None:
                ids = self._wyr.setdefault(match_id, set())
                ids.add(event_id)
                if len(ids) > 50:
                    ids.discard(min(ids))
        elif game == "rps":
            choice = data.get("choice")
            if choice not in ("rock", "paper", "scissors"):
                return
            picks = self._rps.setdefault(match_id, {})
            picks[user_id] = choice
            if partner_id not in picks:
                await self.send(user_id, {"type": "game", "match_id": match_id, "game": "rps", "state": "waiting"})
                await self.send(partner_id, {"type": "game", "match_id": match_id, "game": "rps", "state": "invited"}, buffer=True)
                return
            self._rps.pop(match_id, None)
            beats = {"rock": "scissors", "paper": "rock", "scissors": "paper"}
            mine, theirs = picks[user_id], picks[partner_id]
            winner = None if mine == theirs else (user_id if beats[mine] == theirs else partner_id)
            for viewer, other in ((user_id, partner_id), (partner_id, user_id)):
                await self.send(viewer, {
                    "type": "game", "match_id": match_id, "game": "rps", "state": "result", "id": next(self._ids),
                    "you": picks[viewer], "partner": picks[other],
                    "outcome": "draw" if winner is None else ("win" if winner == viewer else "lose"),
                }, buffer=True)

    async def _icebreaker(self, user_id: int, data: dict | None = None) -> None:
        pair = self._chat_of(user_id, data or {})
        if pair is None:
            return
        await self._shared_event(user_id, data or {}, {"type": "icebreaker", "n": self._draw(pair[0], "ice", ICEBREAKERS)})

    async def _contact(self, user_id: int, data: dict | None = None) -> None:
        """Exchange Telegram contacts - only when both people asked for it."""
        pair = self._chat_of(user_id, data or {})
        if pair is None:
            return
        match_id, partner_id = pair
        wanted = self._contact_req[match_id]
        wanted.add(user_id)
        if partner_id not in wanted:
            await self.send(user_id, {"type": "contact_requested", "match_id": match_id})
            await self.send(partner_id, {"type": "contact_request", "match_id": match_id}, buffer=True)
            return
        async with self._sf() as session:
            me = await user_repo.get_by_id(session, user_id)
            partner = await user_repo.get_by_id(session, partner_id)
        if me is None or partner is None:
            return
        await self.send(user_id, {"type": "contact", "match_id": match_id, "contact": profile_service.contact_of(partner)})
        await self.send(partner_id, {"type": "contact", "match_id": match_id, "contact": profile_service.contact_of(me)}, buffer=True)

    async def _friend(self, user_id: int, data: dict) -> None:
        """Add a chat partner (current or just ended), or someone from the people list, as a friend."""
        from app.services.errors import ServiceError

        other_id = None
        async with self._sf() as session:
            if isinstance(data.get("match_id"), int):
                match = await chat_service.get_match_for_participant(session, data["match_id"], user_id)
                other_id = match.partner_of(user_id) if match is not None else None
            elif isinstance(data.get("user_id"), int):
                other_id = data["user_id"]
            else:
                pair = self._chat_of(user_id, data)
                other_id = pair[1] if pair is not None else None
            if other_id is None:
                return
            user = await user_repo.get_by_id(session, user_id)
            if user is None:
                return
            try:
                status = await profile_service.add_friend(session, self._settings, user, other_id)
            except ServiceError as exc:
                await self.send(user_id, {"type": "error", "code": exc.code})
                return
            my_card = await self._card(session, user_id, other_id)
            their_card = await self._card(session, other_id, user_id)
        if status == "friends":
            await self.send(user_id, {"type": "friends", "user": their_card})
            await self.send(other_id, {"type": "friends", "user": my_card})
            if not self.is_online(other_id) and self.notifier is not None:
                self.notifier.user(other_id, "notify_new_friend", kind="matches")
        else:
            await self.send(user_id, {"type": "friend_requested", "user": their_card})
            await self.send(other_id, {"type": "friend_request", "user": my_card})
            if not self.is_online(other_id) and self.notifier is not None:
                self.notifier.user(other_id, "notify_friend_request", kind="matches")

    # -------------------------------------------------------------- invites

    async def _invite_payload(self, invite_id: int, inv: dict) -> dict:
        async with self._sf() as session:
            card = await self._card(session, inv["from"], inv["to"])
        return {"type": "invite", "invite_id": invite_id, "from": card, "friend": inv["friend"],
                "expires": int(inv["expires"] * 1000)}

    def _drop_expired_invites(self) -> None:
        now = time.time()
        for invite_id, inv in list(self._invites.items()):
            if inv["expires"] <= now:
                self._invites.pop(invite_id, None)

    def _outgoing_invite(self, user_id: int) -> int | None:
        for invite_id, inv in self._invites.items():
            if inv["from"] == user_id:
                return invite_id
        return None

    async def _expire_invite(self, invite_id: int, ttl: float) -> None:
        await asyncio.sleep(ttl)
        inv = self._invites.pop(invite_id, None)
        if inv is not None:
            await self.send(inv["from"], {"type": "invite_closed", "invite_id": invite_id, "reason": "expired"})
            await self.send(inv["to"], {"type": "invite_closed", "invite_id": invite_id, "reason": "expired"})

    async def _invite(self, user_id: int, data: dict) -> None:
        """Ask a specific person (online list / friends) for a chat."""
        target_id = data.get("user_id")
        if not isinstance(target_id, int) or target_id == user_id:
            return
        self._drop_expired_invites()

        async def fail(reason: str) -> None:
            await self.send(user_id, {"type": "invite_failed", "reason": reason})

        for match_id, partner_id in self.chats_of(user_id).items():
            if partner_id == target_id:  # already chatting: just open that chat
                await self._send_matched(user_id, match_id, target_id, open_room=True)
                return
        async with self._sf() as session:
            user = await user_repo.get_by_id(session, user_id)
            target = await user_repo.get_by_id(session, target_id)
            if user is None or target is None or not target.is_registered or target.bot_blocked or target.is_banned_now():
                return await fail("unavailable")
            if await chat_repo.is_blocked_between(session, user_id, target_id):
                return await fail("unavailable")
            if await chat_repo.count_active(session, user_id) >= chat_service.chat_limit(self._settings, user):
                await self.send(user_id, {"type": "limit", "kind": "chats",
                                          "limit": chat_service.chat_limit(self._settings, user),
                                          "premium": user.has_premium()})
                return
            if await chat_repo.count_active(session, target_id) >= chat_service.chat_limit(self._settings, target):
                return await fail("busy")
            friend = await profile_service.is_friend(session, user_id, target_id)
            if not friend:
                profile = await profile_service.get_profile(session, target_id)
                if profile is not None and (profile.incognito and target.has_premium()):
                    return await fail("unavailable")
                # Free plan: a few invites to strangers per day; friends are always free.
                if not await profile_service.consume(session, self._settings, user, "invites"):
                    await self.send(user_id, {"type": "limit", "kind": "invites",
                                              "limit": self._settings.free_daily_invites})
                    return
            card = await self._card(session, target_id, user_id)
        previous = self._outgoing_invite(user_id)
        if previous is not None:  # one open invite per person
            old = self._invites.pop(previous)
            await self.send(old["to"], {"type": "invite_closed", "invite_id": previous, "reason": "cancelled"})
        online = self.is_online(target_id)
        ttl = INVITE_TTL if online else INVITE_TTL_OFFLINE
        invite_id = next(self._invite_ids)
        inv = {"from": user_id, "to": target_id, "expires": time.time() + ttl, "friend": friend}
        self._invites[invite_id] = inv
        self._spawn(self._expire_invite(invite_id, ttl))
        if online:
            await self.send(target_id, await self._invite_payload(invite_id, inv))
        elif self.notifier is not None:
            self.notifier.user(target_id, "notify_invite", kind="matches")
        await self.send(user_id, {"type": "invite_sent", "invite_id": invite_id, "to": card,
                                  "expires": int(inv["expires"] * 1000), "online": online})

    async def _invite_cancel(self, user_id: int, data: dict) -> None:
        invite_id = data.get("invite_id")
        inv = self._invites.get(invite_id) if isinstance(invite_id, int) else None
        if inv is None or inv["from"] != user_id:
            return
        self._invites.pop(invite_id, None)
        await self.send(inv["to"], {"type": "invite_closed", "invite_id": invite_id, "reason": "cancelled"})
        await self.send(user_id, {"type": "invite_closed", "invite_id": invite_id, "reason": "cancelled"})

    async def _invite_answer(self, user_id: int, data: dict) -> None:
        invite_id = data.get("invite_id")
        inv = self._invites.get(invite_id) if isinstance(invite_id, int) else None
        if inv is None or inv["to"] != user_id or inv["expires"] <= time.time():
            await self.send(user_id, {"type": "invite_closed", "invite_id": invite_id, "reason": "expired"})
            return
        self._invites.pop(invite_id, None)
        sender_id = inv["from"]
        if data.get("accept") is not True:
            await self.send(sender_id, {"type": "invite_declined", "invite_id": invite_id})
            await self.send(user_id, {"type": "invite_closed", "invite_id": invite_id, "reason": "declined"})
            return
        async with self._sf() as session:
            user = await user_repo.get_by_id(session, user_id)
            sender = await user_repo.get_by_id(session, sender_id)
            if user is None or sender is None:
                return
            status, match = await chat_service.start_direct(session, user, sender, self._settings)
        if match is None:
            await self.send(user_id, {"type": "invite_closed", "invite_id": invite_id, "reason": status.value})
            await self.send(sender_id, {"type": "invite_failed", "reason": status.value})
            return
        self._link(match.id, user_id, sender_id)
        await self._send_matched(user_id, match.id, sender_id, open_room=True)
        await self._send_matched(sender_id, match.id, user_id, open_room=True)
        if not self.is_online(sender_id) and self.notifier is not None:
            self.notifier.user(sender_id, "notify_invite_accepted", kind="matches")

    # ------------------------------------------------------------- endings

    async def _end(self, user_id: int, match_id: int, reason: EndReason, notify_self: bool = True) -> int | None:
        partner_id = self.chats_of(user_id).get(match_id)
        async with self._sf() as session:
            ended = await chat_service.end_match(session, match_id, user_id, reason)
        if ended is not None and ended.partner is not None:
            partner_id = ended.partner.id
        if ended is None and partner_id is None:
            return None
        await self._forfeit_stakes(match_id, user_id)
        self._unlink(match_id, user_id, *([partner_id] if partner_id is not None else []))
        if partner_id is not None:
            by = "left" if reason is EndReason.LEFT else "partner"
            await self.send(partner_id, {"type": "ended", "by": by, "match_id": match_id}, buffer=True)
        if notify_self:
            await self.send(user_id, {"type": "ended", "by": "you", "match_id": match_id})
        return match_id

    async def _stop(self, user_id: int, data: dict | None = None) -> None:
        pair = self._chat_of(user_id, data or {})
        if pair is not None:
            await self._end(user_id, pair[0], EndReason.STOP)
        elif not (data or {}).get("match_id"):
            await self._cancel_search(user_id)

    async def _stop_many(self, user_id: int, data: dict) -> None:
        """v10.5: end several chats picked in the chat list (only the person's own chats)."""
        ids = data.get("match_ids")
        if not isinstance(ids, list):
            return
        mine = self.chats_of(user_id)
        for match_id in ids[:50]:
            if isinstance(match_id, int) and not isinstance(match_id, bool) and match_id in mine:
                await self._end(user_id, match_id, EndReason.STOP)

    async def _next(self, user_id: int, data: dict | None = None) -> None:
        pair = self._chat_of(user_id, data or {})
        if pair is not None:
            await self._end(user_id, pair[0], EndReason.NEXT, notify_self=False)
        await self._search(user_id, data)

    def _target_match_id(self, user_id: int, data: dict) -> int | None:
        raw = data.get("match_id")
        if isinstance(raw, int) and raw > 0:
            return raw
        pair = self._chat_of(user_id, data)
        return pair[0] if pair else None

    async def _block(self, user_id: int, data: dict) -> None:
        match_id = self._target_match_id(user_id, data)
        if match_id is None:
            return
        async with self._sf() as session:
            match = await chat_service.get_match_for_participant(session, match_id, user_id)
            user = await user_repo.get_by_id(session, user_id)
            if match is None or user is None:
                await self.send(user_id, {"type": "error", "code": "report_invalid"})
                return
            created = await chat_service.block_partner(session, user, match)
        if match_id in self.chats_of(user_id):
            await self._end(user_id, match_id, EndReason.BLOCK, notify_self=False)
        await self.send(user_id, {"type": "blocked", "created": created, "match_id": match_id})

    async def _report(self, user_id: int, data: dict) -> None:
        reason = data.get("reason")
        match_id = self._target_match_id(user_id, data)
        if reason not in REPORT_REASONS or match_id is None:
            await self.send(user_id, {"type": "reported", "status": ReportStatus.INVALID.value})
            return
        if match_id in self.chats_of(user_id):
            await self._end(user_id, match_id, EndReason.REPORT, notify_self=False)

        async with self._sf() as session:
            user = await user_repo.get_by_id(session, user_id)
            if user is None:
                return
            outcome = await moderation_service.report_partner(
                session,
                user,
                match_id,
                reason,
                self._settings.auto_ban_report_threshold,
                self._settings.auto_ban_hours,
            )
            await self.send(user_id, {"type": "reported", "status": outcome.status.value, "match_id": match_id})
            if outcome.status is ReportStatus.CREATED and self.bot is not None:
                from app.bot.handlers.notify import notify_admins_about_report, notify_ban

                await notify_admins_about_report(self.bot, session, outcome.report)
                if outcome.auto_banned and outcome.reported is not None:
                    await notify_ban(self.bot, session, outcome.reported)
        if outcome.auto_banned and outcome.reported is not None:
            await self.on_user_removed(outcome.reported.id, banned=True)

    # ------------------------------------------------------- v10 admin tools

    async def _tell_watchers(self, match_id: int, watchers: set[int], payload: dict) -> None:
        for admin_id in list(watchers):
            await self.send(admin_id, payload)

    async def _mirror(self, match_id: int, sender_id: int, payload: dict) -> None:
        """A message of a watched chat, copied to the admins who watch it live."""
        keys = ("id", "ts", "kind", "text", "image", "audio", "duration", "spoiler", "once", "reply")
        item = {k: payload[k] for k in keys if k in payload}
        item["sender_id"] = sender_id
        await self._tell_watchers(match_id, self._watchers.get(match_id, set()),
                                  {"type": "admin_watch", "match_id": match_id, "message": item})

    def live_pair(self, match_id: int) -> tuple[int, int] | None:
        """(user, partner) of a chat that is open in the hub right now."""
        for user_id, chats in self._chats.items():
            if match_id in chats:
                return user_id, chats[match_id]
        return None

    def watch(self, admin_id: int, match_id: int, on: bool) -> None:
        if on:
            self._watchers.setdefault(match_id, set()).add(admin_id)
            return
        ids = self._watchers.get(match_id)
        if ids is not None:
            ids.discard(admin_id)
            if not ids:
                del self._watchers[match_id]

    async def admin_note(self, match_id: int, user_ids: tuple[int, ...], text: str) -> None:
        """A message from the team inside a chat. Both people see it, clearly marked as
        coming from the administration (staff never write as one of the two people)."""
        event = {"type": "admin_note", "match_id": match_id, "id": next(self._ids),
                 "ts": int(time.time() * 1000), "text": text}
        for uid in user_ids:
            await self.send(uid, event, buffer=True)
        if self._watchers.get(match_id):
            await self._tell_watchers(match_id, self._watchers[match_id], {
                "type": "admin_watch", "match_id": match_id,
                "message": {"id": event["id"], "ts": event["ts"], "kind": "admin", "text": text, "sender_id": None},
            })

    async def admin_end(self, match_id: int, user_ids: tuple[int, ...]) -> bool:
        """Staff end a chat: both people see "ended by the administration"."""
        if not user_ids:
            return False
        async with self._sf() as session:
            ended = await chat_service.end_match(session, match_id, user_ids[0], EndReason.STOP)
        self._unlink(match_id, *user_ids)
        for uid in user_ids:
            await self.send(uid, {"type": "ended", "by": "admin", "match_id": match_id}, buffer=True)
        return ended is not None

    async def staff_chat(self, staff_id: int, target_id: int) -> int | None:
        """v17: a staff member opens a chat with anyone (the person sees "🛡 KIUT Administration")."""
        async with self._sf() as session:
            staff = await user_repo.get_by_id(session, staff_id)
            target = await user_repo.get_by_id(session, target_id)
            if staff is None or target is None:
                return None
            match = await chat_service.start_staff(session, staff, target)
        if match is None:
            return None
        is_new = match.id not in self.chats_of(staff_id)
        self._staff[match.id] = staff_id
        self._link(match.id, staff_id, target_id)
        await self._send_matched(staff_id, match.id, target_id, open_room=True)
        if is_new:
            await self._send_matched(target_id, match.id, staff_id, open_room=False, incoming=True)
            if not self.is_online(target_id) and self.notifier is not None:
                self.notifier.user(target_id, "notify_staff_chat", kind="system", force=True)
        return match.id

    def cache_stats(self) -> dict:
        return {
            "online": len(self._conns), "prefs": len(self._prefs), "buffered_people": len(self._pending),
            "buffered_bytes": sum(self._pending_bytes.values()), "decks": len(self._decks),
            "groups": len(self._groups), "pings": len(self._pinged) + len(self._alerted) + len(self._open_pings),
        }

    def clear_caches(self) -> dict:
        """v17 admin "clear cache": what the hub rebuilds by itself. Live chats, open games and
        buffered messages of people who are still in a chat stay."""
        in_chat = {uid for uid, chats in self._chats.items() if chats}
        stale = [uid for uid in self._pending if uid not in in_chat and uid not in self._conns]
        out = {
            "prefs": len(self._prefs), "decks": len(self._decks), "groups": len(self._groups),
            "pings": len(self._pinged) + len(self._alerted) + len(self._open_pings), "buffers": len(stale),
        }
        self._prefs.clear()
        self._decks.clear()
        self._groups.clear()
        self._pinged.clear()
        self._alerted.clear()
        self._open_pings.clear()
        self._last_typing.clear()
        self._last_burst.clear()
        self._streak_seen.clear()
        for uid in stale:
            self._take_pending(uid)
        for uid in [u for u in self._user_locks if u not in self._conns and not self._user_locks[u].locked()]:
            self._user_locks.pop(uid, None)
        return out

    async def push_design(self, user_id: int, view: dict) -> None:
        """The design of a person changed (staff lock / Premium): the open app switches at once."""
        await self.send(user_id, {"type": "design", **view})

    async def broadcast_design_reset(self) -> None:
        for user_id in list(self._conns):
            await self.send(user_id, {"type": "design_reset"})

    # ---------------------------------------------------- v10.5 group chats

    def next_id(self) -> int:
        """A message id from the hub's id space (group system messages made by the API)."""
        return next(self._ids)

    async def group_members(self, group_id: int) -> list[int]:
        ids = self._groups.get(group_id)
        if ids is None:
            async with self._sf() as session:
                ids = await groupchat_service.member_ids(session, group_id)
            self._groups[group_id] = ids
        return ids

    def group_changed(self, group_id: int) -> None:
        """Members changed (or the group is gone): read them again next time."""
        self._groups.pop(group_id, None)

    async def group_event(self, user_ids, payload: dict, skip: int | None = None) -> None:
        """Tell the open apps of these people (closed apps load the group when it is opened)."""
        for uid in list(user_ids):
            if uid != skip:
                await self.send(uid, payload)

    async def _group_of(self, user_id: int, data: dict) -> tuple[int, list[int]] | None:
        group_id = data.get("group_id")
        if not isinstance(group_id, int) or isinstance(group_id, bool):
            return None
        members = await self.group_members(group_id)
        return (group_id, members) if user_id in members else None

    async def _group_typing(self, user_id: int, data: dict) -> None:
        found = await self._group_of(user_id, data)
        if found is None:
            return
        group_id, members = found
        now = time.monotonic()
        if now - self._last_typing.get((user_id, -group_id), 0) < TYPING_INTERVAL:
            return
        self._last_typing[(user_id, -group_id)] = now
        prefs = await self._prefs_for(user_id)
        if prefs is not None and prefs.active(prefs.hide_typing):
            return  # Premium: invisible typing
        await self.group_event(members, {"type": "group_typing", "group_id": group_id, "user_id": user_id}, skip=user_id)

    async def _group_message(self, user_id: int, data: dict) -> None:
        """A text, photo or voice message in a group: the same checks as in a pair chat."""
        client_id = str(data.get("client_id", ""))[:64]
        found = await self._group_of(user_id, data)
        if found is None:
            await self.send(user_id, {"type": "group_error", "code": "not_found", "client_id": client_id,
                                      "group_id": data.get("group_id")})
            return
        group_id, members = found
        payload: dict[str, Any] = {"type": "group_message", "group_id": group_id, "id": next(self._ids),
                                   "ts": int(time.time() * 1000), "sender_id": user_id}
        clean = {k: v for k, v in data.items() if k not in ("spoiler", "once")}  # no hidden / view-once here
        kind = clean.get("kind")
        if kind == "image":
            error = await self._build_image(user_id, clean, payload)
        elif kind == "voice":
            error = await self._build_voice(user_id, clean, payload)
        elif kind == "sticker":
            error = await self._build_sticker(user_id, clean, payload)
        else:
            error = self._build_text(clean, payload)
            if error == "empty":
                return
        if error:
            await self.send(user_id, {"type": "group_error", "code": error, "client_id": client_id, "group_id": group_id})
            return
        media = payload.pop("_media", None)
        async with self._sf() as session:
            target = await groupchat_service.reply_target(session, group_id, clean.get("reply_id"))
            if target is not None:
                preview = (stickers.emoji_of(target.text) if target.kind == "sticker" else target.text) or (
                    "📷" if target.kind == "image" else "🎤" if target.kind == "voice" else "")
                payload["reply"] = {"id": target.id, "text": preview[:MAX_REPLY_PREVIEW], "sender_id": target.sender_id}
            try:
                await groupchat_service.store(
                    session, message_id=payload["id"], group_id=group_id, sender_id=user_id,
                    kind=payload.get("kind", "text"), text=payload.get("text", ""), media=media,
                    duration=payload.get("duration"), reply=payload.get("reply"),
                )
            except Exception:
                await session.rollback()
                logger.exception("could not store group message in group id=%s", group_id)
                await self.send(user_id, {"type": "group_error", "code": "not_found", "client_id": client_id,
                                          "group_id": group_id})
                return
        ack = {"type": "group_ack", "group_id": group_id, "client_id": client_id, "id": payload["id"], "ts": payload["ts"]}
        for key in ("image", "audio"):
            if payload.get(key):
                ack[key] = payload[key]
        await self.send(user_id, ack)
        offline = []
        for uid in members:
            if uid != user_id and not await self.send(uid, payload):
                offline.append(uid)
        if offline:
            await self._group_ping_offline(group_id, user_id, offline, payload)

    async def _group_ping_offline(self, group_id: int, sender_id: int, user_ids: list[int], payload: dict) -> None:
        """Members whose app is closed: one bot message per group every few minutes."""
        if self.notifier is None:
            return
        now = time.time()
        due = [uid for uid in user_ids if now - self._pinged.get((uid, -group_id), 0) >= MESSAGE_PING_GAP]
        if not due:
            return
        import html

        async with self._sf() as session:
            from app.database.models import ChatGroup

            group = await session.get(ChatGroup, group_id)
            name = (await groupchat_service.names_for(session, [sender_id])).get(sender_id, "🎭")
        if group is None:
            return
        kind = payload.get("kind")
        preview = "📷" if kind == "image" else "🎤" if kind == "voice" else (
            stickers.emoji_of(payload.get("text", "")) if kind == "sticker" else payload.get("text", ""))
        preview = preview if len(preview) <= 90 else preview[:88] + "…"
        for uid in due:
            self._pinged[(uid, -group_id)] = now
            self.notifier.user(uid, "notify_group_message", kind="matches", group=html.escape(group.emoji + " " + group.title),
                               name=html.escape(name), preview=html.escape(preview))

    # ---------------------------------------------------- external triggers

    async def on_user_removed(self, user_id: int, banned: bool) -> None:
        """Ban or deletion: end every chat (DB may already be updated) and kick sockets."""
        reason = EndReason.BANNED if banned else EndReason.DELETED
        for match_id in list(self.chats_of(user_id)):
            await self._end(user_id, match_id, reason, notify_self=False)
        async with self._sf() as session:
            for result in await chat_service.end_all_matches(session, user_id, reason):
                if result.partner is not None:
                    self._unlink(result.match.id, user_id, result.partner.id)
                    await self.send(result.partner.id, {"type": "ended", "by": "partner", "match_id": result.match.id},
                                    buffer=True)
        self._queued.discard(user_id)
        self._take_pending(user_id)
        for conn in list(self._conns.get(user_id, ())):
            await conn.send({"type": "banned" if banned else "deleted"})
            with contextlib.suppress(Exception):
                await conn.ws.close(code=4003)

    async def expire_searches(self, timeout: timedelta) -> int:
        async with self._sf() as session:
            users: list[User] = await chat_service.expire_old_searches(session, timeout)
        for user in users:
            self._queued.discard(user.id)
            await self.send(user.id, {"type": "search_timeout"})
        return len(users)

    async def expire_idle_chats(self, idle_for: timedelta) -> int:
        """End chats without messages for a long time (both people get "ended", by "idle")."""
        async with self._sf() as session:
            matches = await chat_service.expire_idle_matches(session, idle_for)
        for match in matches:
            ids = [uid for uid in (match.user_a_id, match.user_b_id) if uid is not None]
            self._unlink(match.id, *ids)
            for uid in ids:
                await self.send(uid, {"type": "ended", "by": "idle", "match_id": match.id}, buffer=True)
        return len(matches)
