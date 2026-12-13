"""Tiny JSON-based i18n.

Texts live in app/localization/locales/<lang>.json. Every language must have
the same keys and the same {placeholders} - tests/test_localization.py
checks this.
"""

from __future__ import annotations

import json
import logging
from functools import lru_cache
from pathlib import Path

logger = logging.getLogger(__name__)

LOCALES_DIR = Path(__file__).parent / "locales"
SUPPORTED_LANGUAGES = ("uz", "ru", "en")
DEFAULT_LANGUAGE = "uz"
LANGUAGE_NAMES = {"uz": "Oʻzbekcha", "ru": "Русский", "en": "English"}


@lru_cache
def load_locale(lang: str) -> dict[str, str]:
    with (LOCALES_DIR / f"{lang}.json").open(encoding="utf-8") as fh:
        return json.load(fh)


def resolve_language(code: str | None) -> str:
    """Map a Telegram language_code (e.g. 'ru-RU') to a supported language."""
    if code:
        short = code.split("-")[0].lower()
        if short in SUPPORTED_LANGUAGES:
            return short
    return DEFAULT_LANGUAGE


def t(lang: str | None, key: str, **kwargs: object) -> str:
    lang = lang if lang in SUPPORTED_LANGUAGES else DEFAULT_LANGUAGE
    text = load_locale(lang).get(key)
    if text is None:
        logger.error("missing translation key=%s lang=%s", key, lang)
        text = load_locale(DEFAULT_LANGUAGE).get(key, key)
    return text.format(**kwargs) if kwargs else text


_PUBLIC_SHARED_KEYS = {
    "choose_language", "terms", "rules", "privacy", "throttled", "error_generic",
    "report_sent", "report_duplicate", "report_invalid", "partner_blocked",
    "already_blocked", "links_blocked", "search_timeout", "banned_temp", "banned_perm",
}


def public_strings(lang: str) -> dict[str, str]:
    """Texts sent to the Mini App (no admin texts)."""
    locale = load_locale(lang if lang in SUPPORTED_LANGUAGES else DEFAULT_LANGUAGE)
    return {
        k: v
        for k, v in locale.items()
        if k.startswith(("app_", "reason_", "kind_", "sec_", "fac_", "seg_", "int_")) or k in _PUBLIC_SHARED_KEYS
    }


def all_translations(key: str) -> frozenset[str]:
    """The text of `key` in every language - used to match reply buttons."""
    return frozenset(load_locale(lang)[key] for lang in SUPPORTED_LANGUAGES)
