"""Text helpers shared by chat, community and dating."""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone

# Tashkent is UTC+5 all year (no DST); avoids needing tzdata on Windows.
TASHKENT_TZ = timezone(timedelta(hours=5))

_LINK_RE = re.compile(
    r"(https?://|www\.|t\.me/|telegram\.me/|@\w{4,}|\b[\w-]+\.(com|uz|ru|net|org|io|me|link|xyz|info)\b)",
    re.IGNORECASE,
)
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f​-‏‪-‮⁦-⁩]")
_MANY_NEWLINES = re.compile(r"\n{3,}")


def contains_link(text: str) -> bool:
    """Links, Telegram handles and domains are blocked to stop spam and deanonymisation."""
    return bool(_LINK_RE.search(text))


def clean_text(value: object, max_len: int) -> str:
    """Strip control / bidi characters and extra blank lines. Returns '' when not a string."""
    if not isinstance(value, str):
        return ""
    text = _CONTROL_RE.sub("", value.replace("\r\n", "\n").replace("\r", "\n"))
    text = _MANY_NEWLINES.sub("\n\n", text).strip()
    return text[: max_len + 1]  # one extra char so callers can detect "too long"


def tashkent_date(moment: datetime) -> date:
    return moment.astimezone(TASHKENT_TZ).date()


def tashkent_day_start(moment: datetime) -> datetime:
    local = moment.astimezone(TASHKENT_TZ)
    return local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
