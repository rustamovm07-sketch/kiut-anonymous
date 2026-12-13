"""Security helpers: rate limiting, token generation, input parsing."""

from __future__ import annotations

import re
import secrets
import time
from collections import defaultdict, deque
from datetime import timedelta
from typing import Protocol

REFERRAL_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"  # no look-alike characters
REFERRAL_CODE_LENGTH = 8


def generate_referral_code(length: int = REFERRAL_CODE_LENGTH) -> str:
    return "".join(secrets.choice(REFERRAL_ALPHABET) for _ in range(length))


_REFERRAL_RE = re.compile(rf"^[{REFERRAL_ALPHABET}]{{{REFERRAL_CODE_LENGTH}}}$")


def is_valid_referral_code(code: str) -> bool:
    return bool(_REFERRAL_RE.match(code))


_DURATION_RE = re.compile(r"^(\d{1,4})([mhd])$")
_DURATION_UNITS = {"m": "minutes", "h": "hours", "d": "days"}
MAX_BAN = timedelta(days=3650)


def parse_duration(value: str) -> timedelta | None:
    """Parse '30m', '12h', '7d'. Returns None for 'perm'/'permanent'.

    Raises ValueError on invalid input.
    """
    value = value.strip().lower()
    if value in {"perm", "permanent", "forever"}:
        return None
    match = _DURATION_RE.match(value)
    if not match:
        raise ValueError("invalid duration")
    amount = int(match.group(1))
    if amount <= 0:
        raise ValueError("duration must be positive")
    delta = timedelta(**{_DURATION_UNITS[match.group(2)]: amount})
    if delta > MAX_BAN:
        raise ValueError("duration too long")
    return delta


class RateLimiter(Protocol):
    async def hit(self, key: str, limit: int, window: int) -> bool:
        """Register one event. Return True if allowed, False if limit exceeded."""


class MemoryRateLimiter:
    """Sliding-window limiter for a single process."""

    def __init__(self) -> None:
        self._events: dict[str, deque[float]] = defaultdict(deque)
        self._last_cleanup = time.monotonic()

    async def hit(self, key: str, limit: int, window: int) -> bool:
        now = time.monotonic()
        events = self._events[key]
        while events and events[0] <= now - window:
            events.popleft()
        allowed = len(events) < limit
        if allowed:
            events.append(now)
        self._maybe_cleanup(now, window)
        return allowed

    async def reset(self) -> int:
        """v17 admin "clear cache": forget every counter. -> keys dropped"""
        count = len(self._events)
        self._events.clear()
        return count

    def _maybe_cleanup(self, now: float, window: int) -> None:
        if now - self._last_cleanup < 300:
            return
        self._last_cleanup = now
        stale = [k for k, ev in self._events.items() if not ev or ev[-1] <= now - window]
        for k in stale:
            del self._events[k]


class RedisRateLimiter:
    """Fixed-window limiter shared by all bot processes."""

    def __init__(self, redis) -> None:  # redis.asyncio.Redis
        self._redis = redis

    async def hit(self, key: str, limit: int, window: int) -> bool:
        bucket = int(time.time() // window)
        redis_key = f"rl:{key}:{bucket}"
        pipe = self._redis.pipeline()
        pipe.incr(redis_key)
        pipe.expire(redis_key, window + 1)
        count, _ = await pipe.execute()
        return int(count) <= limit
