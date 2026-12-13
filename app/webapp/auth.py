"""Telegram Mini App authentication.

The client sends `Telegram.WebApp.initData`. It is signed by Telegram with a
key derived from the bot token, so a valid hash proves the user id is real.
https://core.telegram.org/bots/webapps#validating-data-received-via-the-mini-app
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from urllib.parse import parse_qsl


class InitDataError(Exception):
    pass


@dataclass(slots=True, frozen=True)
class TelegramIdentity:
    telegram_id: int
    username: str | None
    language_code: str | None
    start_param: str | None
    first_name: str | None = None
    last_name: str | None = None
    is_premium: bool | None = None


def _secret_key(bot_token: str) -> bytes:
    return hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()


def sign_init_data(fields: dict[str, str], bot_token: str) -> str:
    """Build a signed initData string (used by tests)."""
    check = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
    digest = hmac.new(_secret_key(bot_token), check.encode(), hashlib.sha256).hexdigest()
    from urllib.parse import urlencode

    return urlencode({**fields, "hash": digest})


def validate_init_data(
    init_data: str, bot_token: str, max_age: int, now: float | None = None
) -> TelegramIdentity:
    if not init_data or len(init_data) > 8192:
        raise InitDataError("empty or too long")
    try:
        pairs = parse_qsl(init_data, keep_blank_values=True, strict_parsing=True)
    except ValueError as exc:
        raise InitDataError("malformed") from exc

    data = dict(pairs)
    if len(data) != len(pairs):
        raise InitDataError("duplicate fields")
    received_hash = data.pop("hash", None)
    if not received_hash:
        raise InitDataError("no hash")

    check = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
    expected = hmac.new(_secret_key(bot_token), check.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, received_hash):
        raise InitDataError("bad signature")

    try:
        auth_date = int(data["auth_date"])
    except (KeyError, ValueError) as exc:
        raise InitDataError("no auth_date") from exc
    current = now if now is not None else time.time()
    if current - auth_date > max_age or auth_date - current > 60:
        raise InitDataError("expired")

    try:
        user = json.loads(data["user"])
        telegram_id = int(user["id"])
    except (KeyError, ValueError, TypeError) as exc:
        raise InitDataError("no user") from exc
    if user.get("is_bot"):
        raise InitDataError("bots are not allowed")

    def _text(key: str, limit: int) -> str | None:
        value = user.get(key)
        if not isinstance(value, str):
            return None
        value = value.strip()
        return value[:limit] or None

    premium = user.get("is_premium")
    return TelegramIdentity(
        telegram_id=telegram_id,
        username=_text("username", 64),
        language_code=_text("language_code", 8),
        start_param=(data.get("start_param") or None),
        first_name=_text("first_name", 64),
        last_name=_text("last_name", 64),
        is_premium=bool(premium) if isinstance(premium, bool) else None,
    )
