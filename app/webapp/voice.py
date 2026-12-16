"""v24.2 the live voice room ("Ovozli chat"): everyone can come in and listen, up to MAX_SPEAKERS
talk at the same time (a free place on the "stage" = the microphone).

How the sound travels: the app records 16 kHz mono, sends 20 ms pieces (µ-law, 320 bytes) over
its own WebSocket (/ws/voice) only while the person speaks (silence is not sent); the server
adds the speaker's place number (1 byte) and passes the piece to everyone else in the room.
Plain WebSocket over HTTPS, so it works behind every mobile operator NAT, no TURN server needed.
Every listener has a small queue with its own writer: a slow phone drops old pieces instead of
slowing the room down.

Nothing is recorded or stored. Moderators / admins can take someone out of the room (they cannot
come back for KICK_MINUTES).
"""

from __future__ import annotations

import asyncio
import contextlib
import itertools
import json
import logging
import time
from dataclasses import dataclass, field

from starlette.websockets import WebSocket, WebSocketDisconnect, WebSocketState

from app.database.repositories import user_repo

logger = logging.getLogger(__name__)

ROOM = "main"
MAX_LISTENERS = 200
MAX_SPEAKERS = 6
FRAME_MAX = 1024  # bytes of one sound piece (20 ms µ-law = 320)
FRAMES_PER_SECOND = 70  # a little above 50 (20 ms pieces)
QUEUE_MAX = 40  # pieces waiting for one listener (~0.8 s); older ones are dropped
AUTH_TIMEOUT = 10
KICK_MINUTES = 10
NAME_MAX = 40


@dataclass(eq=False)
class VoiceConn:
    ws: WebSocket
    uid: int
    cid: int  # a public id of this connection (never the account id)
    name: str
    staff: bool = False
    slot: int | None = None  # place on the stage (1..MAX_SPEAKERS), None = listening
    muted: bool = False
    queue: asyncio.Queue = field(default_factory=lambda: asyncio.Queue(maxsize=QUEUE_MAX))
    writer: asyncio.Task | None = None
    window: list[float] = field(default_factory=lambda: [0.0, 0])  # [second, pieces in it]

    def card(self) -> dict:
        return {"cid": self.cid, "name": self.name, "slot": self.slot, "muted": self.muted, "staff": self.staff}


class VoiceHub:
    def __init__(self, session_factory, settings, authenticate, guard=None) -> None:
        self._sf = session_factory
        self._settings = settings
        self._authenticate = authenticate
        self.guard = guard
        self.room: dict[int, VoiceConn] = {}  # uid -> connection
        self._ids = itertools.count(1)
        self._kicked: dict[int, float] = {}  # uid -> may come back at

    # ------------------------------------------------------------------ info

    def summary(self) -> dict:
        speakers = [c for c in self.room.values() if c.slot is not None]
        return {"count": len(self.room), "speakers": len(speakers), "max_speakers": MAX_SPEAKERS,
                "names": [c.name for c in sorted(speakers, key=lambda c: c.slot)][:MAX_SPEAKERS]}

    def state(self, me: VoiceConn | None = None) -> dict:
        people = sorted(self.room.values(), key=lambda c: (c.slot is None, c.slot or 0, c.cid))
        return {
            "type": "v_state", "count": len(self.room), "max_speakers": MAX_SPEAKERS,
            "speakers": [c.card() for c in people if c.slot is not None],
            "listeners": [c.card() for c in people if c.slot is None][:60],
            "me": me.card() if me is not None else None,
        }

    # ------------------------------------------------------------------ sending

    async def _send_json(self, conn: VoiceConn, payload: dict) -> None:
        self._enqueue(conn, ("t", json.dumps(payload, ensure_ascii=False)))

    def _enqueue(self, conn: VoiceConn, item: tuple) -> None:
        try:
            conn.queue.put_nowait(item)
        except asyncio.QueueFull:
            with contextlib.suppress(asyncio.QueueEmpty):
                conn.queue.get_nowait()  # drop the oldest piece: live sound must not lag behind
            with contextlib.suppress(asyncio.QueueFull):
                conn.queue.put_nowait(item)

    async def _write(self, conn: VoiceConn) -> None:
        while True:
            kind, data = await conn.queue.get()
            if conn.ws.client_state != WebSocketState.CONNECTED:
                return
            try:
                if kind == "b":
                    await conn.ws.send_bytes(data)
                else:
                    await conn.ws.send_text(data)
            except Exception:
                return

    async def _broadcast_state(self) -> None:
        for conn in list(self.room.values()):
            await self._send_json(conn, self.state(conn))

    # ------------------------------------------------------------------ connection

    async def serve(self, ws: WebSocket) -> None:
        await ws.accept()
        try:
            raw = await asyncio.wait_for(ws.receive_text(), AUTH_TIMEOUT)
            message = json.loads(raw)
            if message.get("type") != "auth":
                raise ValueError("auth expected")
            identity = self._authenticate(str(message.get("auth", "")))
        except Exception:
            if self.guard is not None:
                self.guard.auth_failed(ws.client.host if ws.client else None)
            await self._reject(ws, "auth")
            return
        from app.services import admin_service, profile_service

        async with self._sf() as session:
            user = await user_repo.get_by_telegram_id(session, identity.telegram_id)
            if user is None or not user.is_registered:
                await self._reject(ws, "not_registered")
                return
            if user.is_banned_now():
                await self._reject(ws, "banned")
                return
            prof = await profile_service.get_profile(session, user.id)
            name = (prof.nickname if prof is not None and prof.nickname else "")[:NAME_MAX]
            staff = admin_service.can(user, self._settings, "moderate")
        if self._kicked.get(user.id, 0) > time.time():
            await self._reject(ws, "v_kicked")
            return
        old = self.room.pop(user.id, None)
        if old is not None:  # the same person from another phone / tab: the old one leaves
            await self._close(old, 4003)
        if len(self.room) >= MAX_LISTENERS:
            await self._reject(ws, "v_full")
            return
        conn = VoiceConn(ws=ws, uid=user.id, cid=next(self._ids), name=name, staff=staff)
        conn.writer = asyncio.create_task(self._write(conn))
        self.room[user.id] = conn
        await self._broadcast_state()
        try:
            while True:
                message = await ws.receive()
                if message.get("type") == "websocket.disconnect":
                    break
                if message.get("bytes") is not None:
                    self._relay(conn, message["bytes"])
                elif message.get("text") is not None:
                    try:
                        data = json.loads(message["text"])
                    except ValueError:
                        continue
                    if isinstance(data, dict):
                        await self._control(conn, data)
        except WebSocketDisconnect:
            pass
        except RuntimeError:
            pass
        except Exception:
            logger.exception("voice room loop failed for user id=%s", user.id)
        finally:
            if self.room.get(user.id) is conn:
                del self.room[user.id]
                await self._broadcast_state()
            if conn.writer is not None:
                conn.writer.cancel()

    async def _reject(self, ws: WebSocket, code: str) -> None:
        with contextlib.suppress(Exception):
            await ws.send_text(json.dumps({"type": "error", "code": code}))
            await ws.close(code=4001)

    async def _close(self, conn: VoiceConn, code: int) -> None:
        if conn.writer is not None:
            conn.writer.cancel()
        with contextlib.suppress(Exception):
            await conn.ws.close(code=code)

    # ------------------------------------------------------------------ sound

    def _relay(self, conn: VoiceConn, data: bytes) -> None:
        """A sound piece from a speaker -> everyone else (place number first)."""
        if conn.slot is None or conn.muted or not data or len(data) > FRAME_MAX:
            return
        now = time.monotonic()
        window = conn.window
        if now - window[0] >= 1.0:
            window[0], window[1] = now, 0
        window[1] += 1
        if window[1] > FRAMES_PER_SECOND:
            return  # too fast: not a real microphone
        piece = bytes([conn.slot]) + data
        for other in self.room.values():
            if other is not conn:
                self._enqueue(other, ("b", piece))

    # ------------------------------------------------------------------ control

    async def _control(self, conn: VoiceConn, data: dict) -> None:
        kind = data.get("type")
        if kind == "ping":
            await self._send_json(conn, {"type": "pong", "count": len(self.room)})
        elif kind == "mic":
            if data.get("on"):
                if conn.slot is None:
                    taken = {c.slot for c in self.room.values() if c.slot is not None}
                    free = next((s for s in range(1, MAX_SPEAKERS + 1) if s not in taken), None)
                    if free is None:
                        await self._send_json(conn, {"type": "error", "code": "v_stage_full"})
                        return
                    conn.slot, conn.muted = free, False
            else:
                conn.slot, conn.muted = None, False
            await self._broadcast_state()
        elif kind == "mute":
            if conn.slot is not None:
                conn.muted = bool(data.get("on"))
                await self._broadcast_state()
        elif kind == "kick" and conn.staff:
            target = next((c for c in self.room.values() if c.cid == data.get("cid")), None)
            if target is None or target is conn or target.staff:
                return
            self._kicked[target.uid] = time.time() + KICK_MINUTES * 60
            self.room.pop(target.uid, None)
            await self._send_json(target, {"type": "error", "code": "v_kicked"})
            await asyncio.sleep(0.05)
            await self._close(target, 4004)
            await self._broadcast_state()
            logger.info("voice room: staff user id=%s took user id=%s out", conn.uid, target.uid)
        elif kind == "unstage" and conn.staff:
            target = next((c for c in self.room.values() if c.cid == data.get("cid")), None)
            if target is not None and target.slot is not None:
                target.slot, target.muted = None, False
                await self._broadcast_state()

    async def shutdown(self) -> None:
        for conn in list(self.room.values()):
            await self._close(conn, 1001)
        self.room.clear()
