"""v17 chat stickers: big animated emoji (with a short caption in the "kiut" pack).

A sticker is sent as a message of kind "sticker" whose text is "<pack>.<n>" (n from 1).
Who may send a pack: everyone ("free"), people with a tier ("tier"), or people who bought it
with Stars in the shop ("stars"; VIP+ has every pack).
"""

from __future__ import annotations

from app.core import plans

# code -> (access, value, icon, stickers)
#   access "free": value unused; "tier": the lowest tier; "stars": the price in Stars
PACKS: dict[str, tuple[str, object, str, tuple[str, ...]]] = {
    "basic": ("free", None, "😀", ("😀", "😂", "🥰", "😍", "😎", "🤔", "😭", "😡", "👍", "👋", "🙏", "🔥",
                                  "❤️", "🎉", "💯", "😴")),
    # the captions are app_stk_kiut_1 .. app_stk_kiut_12 in the locale files
    "kiut": ("free", None, "🎓", ("👋", "🙏", "😂", "🔥", "😳", "🤝", "🌙", "☀️", "🥺", "😎", "📚", "☕")),
    "love": ("tier", "plus", "💖", ("💖", "💘", "💝", "💞", "💕", "😘", "🥰", "💋", "🌹", "💐", "🫶", "💌")),
    "animals": ("stars", 25, "🐼", ("🐶", "🐱", "🦊", "🐼", "🐸", "🦄", "🐵", "🐧", "🐨", "🐯", "🐰", "🐙")),
    "party": ("stars", 25, "🥳", ("🎉", "🥳", "🎊", "🎂", "🍾", "🎈", "🪩", "💃", "🕺", "🎁", "🎆", "✨")),
    "mood": ("stars", 30, "🤯", ("😤", "🤯", "🥶", "🥵", "🤡", "👻", "💀", "🙈", "🤌", "🫠", "🤓", "😈")),
    "food": ("stars", 20, "🍕", ("🍕", "🍔", "🍟", "🌮", "🍣", "🍩", "🍪", "🍫", "🍿", "🧋", "☕", "🍉")),
    "vip": ("tier", "vip", "💎", ("💎", "👑", "🔱", "🏆", "💰", "🥂", "🛥️", "🏎️", "🚁", "🏰", "🌌", "⭐")),
}
CAPTIONED = {"kiut"}


def parse(code: object) -> tuple[str, int] | None:
    """"love.3" -> ("love", 3) when that sticker exists."""
    if not isinstance(code, str) or "." not in code or len(code) > 24:
        return None
    pack, _, num = code.partition(".")
    if pack not in PACKS or not num.isdigit():
        return None
    n = int(num)
    return (pack, n) if 1 <= n <= len(PACKS[pack][3]) else None


def emoji_of(code: str) -> str:
    parsed = parse(code)
    return PACKS[parsed[0]][3][parsed[1] - 1] if parsed else "🎭"


def can_use(user, pack: str, owned: set[str], settings) -> bool:
    access, value, _, _ = PACKS[pack]
    if access == "free":
        return True
    if access == "tier":
        return plans.at_least(user, value)
    return pack in owned or plans.of(settings, user).stickers_all


def catalog(user, owned: set[str], settings) -> list[dict]:
    return [
        {"code": code, "access": access, "value": value, "icon": icon, "stickers": list(items),
         "captioned": code in CAPTIONED, "owned": can_use(user, code, owned, settings)}
        for code, (access, value, icon, items) in PACKS.items()
    ]
