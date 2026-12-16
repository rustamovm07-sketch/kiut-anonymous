"""v24 protection in front of the Mini App API and the chat WebSocket (in memory, per process).

- Flood: more than `per_minute` requests from one IP in a minute -> that IP is blocked for a while.
  The limit is high on purpose: a whole university Wi-Fi shares one address.
- Guessing / broken clients: `auth_fail_limit` rejected logins (bad or expired Telegram data)
  from one IP in a minute -> blocked.
- Too big requests are refused before they are read (`MAX_BODY`).
- An admin sees the counters and the blocked addresses in the panel and can unblock one.

ErrorCounter keeps the last errors of the process for the admin panel (bot token masked).
Caddy in front adds its own body limit; the firewall and fail2ban guard the server itself.
"""

from __future__ import annotations

import logging
import re
import time
from collections import deque

MAX_BODY = 12 * 1024 * 1024
WINDOW = 60.0
MAX_TRACKED = 50_000  # addresses kept in memory at most (old ones are dropped first)
_TOKEN_RE = re.compile(r"\d{6,12}:[A-Za-z0-9_-]{30,}")


class Guard:
    def __init__(self, per_minute: int = 2400, auth_fail_limit: int = 60, block_seconds: int = 900) -> None:
        self.per_minute = per_minute
        self.auth_fail_limit = auth_fail_limit
        self.block_seconds = block_seconds
        self._hits: dict[str, list[float]] = {}  # ip -> [window start, count]
        self._fails: dict[str, list[float]] = {}
        self._blocked: dict[str, tuple[float, str]] = {}  # ip -> (until, reason)
        self.started = time.time()
        # counters for the admin panel: (unix minute, count) for the last hour
        self._events: dict[str, deque] = {k: deque(maxlen=60) for k in ("requests", "auth_fail", "flood", "blocked", "too_big")}

    # ------------------------------------------------------------------ counters

    def _count(self, kind: str, n: int = 1) -> None:
        minute = int(time.time() // 60)
        q = self._events[kind]
        if q and q[-1][0] == minute:
            q[-1][1] += n
        else:
            q.append([minute, n])

    def last_hour(self, kind: str) -> int:
        since = int(time.time() // 60) - 60
        return sum(c for m, c in self._events[kind] if m > since)

    def _window(self, table: dict[str, list[float]], ip: str, now: float) -> list[float]:
        entry = table.get(ip)
        if entry is None or now - entry[0] >= WINDOW:
            if len(table) >= MAX_TRACKED:
                for old in [k for k, v in table.items() if now - v[0] >= WINDOW][: MAX_TRACKED // 2] or list(table)[: MAX_TRACKED // 2]:
                    table.pop(old, None)
            entry = table[ip] = [now, 0]
        return entry

    # ------------------------------------------------------------------ checks

    def blocked(self, ip: str | None) -> bool:
        if not ip:
            return False
        until = self._blocked.get(ip)
        if until is None:
            return False
        if until[0] <= time.time():
            del self._blocked[ip]
            return False
        self._count("blocked")
        return True

    def hit(self, ip: str | None) -> bool:
        """One request from this IP. False (and a block) when the IP floods."""
        self._count("requests")
        if not ip:
            return True
        now = time.time()
        entry = self._window(self._hits, ip, now)
        entry[1] += 1
        if entry[1] > self.per_minute:
            self.block(ip, "flood")
            self._count("flood")
            return False
        return True

    def auth_failed(self, ip: str | None) -> None:
        self._count("auth_fail")
        if not ip:
            return
        now = time.time()
        entry = self._window(self._fails, ip, now)
        entry[1] += 1
        if entry[1] > self.auth_fail_limit:
            self.block(ip, "auth")

    def too_big(self) -> None:
        self._count("too_big")

    def block(self, ip: str, reason: str) -> None:
        self._blocked[ip] = (time.time() + self.block_seconds, reason)
        logging.getLogger(__name__).warning("guard: %s blocked for %ss (%s)", ip, self.block_seconds, reason)

    def unblock(self, ip: str) -> bool:
        self._hits.pop(ip, None)
        self._fails.pop(ip, None)
        return self._blocked.pop(ip, None) is not None

    def stats(self) -> dict:
        now = time.time()
        blocked = [{"ip": ip, "until": int(until), "left": int(until - now), "reason": reason}
                   for ip, (until, reason) in self._blocked.items() if until > now]
        return {
            "requests_1h": self.last_hour("requests"), "auth_fail_1h": self.last_hour("auth_fail"),
            "flood_1h": self.last_hour("flood"), "refused_1h": self.last_hour("blocked"), "too_big_1h": self.last_hour("too_big"),
            "blocked": sorted(blocked, key=lambda b: -b["left"])[:50],
            "limits": {"per_minute": self.per_minute, "auth_fail": self.auth_fail_limit, "block_minutes": self.block_seconds // 60,
                       "max_body_mb": MAX_BODY // (1024 * 1024)},
        }


def mask(text: str) -> str:
    return _TOKEN_RE.sub("<token>", text)


class ErrorCounter(logging.Handler):
    """Keeps the last ERROR records of this process (for the admin panel)."""

    def __init__(self, keep: int = 200) -> None:
        super().__init__(level=logging.ERROR)
        self.items: deque = deque(maxlen=keep)

    def emit(self, record: logging.LogRecord) -> None:
        try:
            text = record.getMessage()
            if record.exc_info and record.exc_info[1] is not None:
                exc = record.exc_info[1]
                text += f" — {type(exc).__name__}: {exc}"
            self.items.append({"ts": int(record.created), "logger": record.name, "text": mask(text)[:400]})
        except Exception:  # a log handler must never raise
            pass

    def recent(self, hours: int = 24, limit: int = 30) -> tuple[int, list[dict]]:
        since = time.time() - hours * 3600
        items = [i for i in self.items if i["ts"] >= since]
        return len(items), list(reversed(items))[:limit]


ERRORS = ErrorCounter()


def install_error_counter() -> None:
    root = logging.getLogger()
    if ERRORS not in root.handlers:
        root.addHandler(ERRORS)
