"""v17 paid plans ("tiers"): Plus < Pro < Premium < Premium+ < VIP < VIP+.

Every paid tier switches on the classic Premium features (`User.has_premium()` stays True
while any paid time is left). Tiers differ in their limits and in a few features that need
a higher tier (`at_least`). VIP and VIP+ have no chat limit and keep chat history for as
long as the chat lasts (their chats never end for being idle).

`users.tier` holds the tier of the paid time; NULL (people who paid before v17) = Premium.
The "free" and "premium" limits come from the .env settings, the other tiers scale from them.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.core.config import Settings

FREE = "free"
TIERS: tuple[str, ...] = ("plus", "pro", "premium", "premium_plus", "vip", "vip_plus")
RANK = {FREE: 0, **{code: i + 1 for i, code in enumerate(TIERS)}}
DEFAULT_TIER = "premium"
UNLIMITED = 10_000  # "no limit" in counters that need a number
ICONS = {"plus": "✚", "pro": "⚡", "premium": "👑", "premium_plus": "💠", "vip": "💎", "vip_plus": "🔱"}
# Monthly price of a tier as a part of the Premium price (PREMIUM_STARS_PRICE / PREMIUM_PRICE_UZS).
PRICE_SHARE = {"plus": 0.4, "pro": 0.7, "premium": 1.0, "premium_plus": 1.6, "vip": 3.0, "vip_plus": 5.0}


@dataclass(slots=True, frozen=True)
class Perks:
    active_chats: int
    history_hours: int | None  # None = while the chat lasts
    voice_seconds: int
    stories: int
    posts: int
    friends: int
    groups: int  # groups one may create (0 = cannot)
    group_size: int  # people in a group this person creates
    spins: int  # lucky spins a day
    daily_x: int  # daily bonus multiplier
    gift_discount: int  # percent off gifts bought with points
    stickers_all: bool  # every sticker pack included
    idle_forever: bool  # chats never end for being idle
    search_bonus: int  # queue priority


def tier_of(user) -> str:
    """The tier someone has right now ("free" when no paid time is left)."""
    if user is None or not user.has_premium():
        return FREE
    tier = getattr(user, "tier", None)
    return tier if tier in RANK and tier != FREE else DEFAULT_TIER


def rank_of(user) -> int:
    return RANK[tier_of(user)]


def at_least(user, tier: str) -> bool:
    return rank_of(user) >= RANK[tier]


def valid(tier: str) -> bool:
    return tier in TIERS


def perks(settings: Settings, tier: str) -> Perks:
    f, p = settings, settings  # readability: free / premium values from .env
    if tier == FREE:
        return Perks(f.free_active_chats, f.chat_history_hours, f.free_voice_seconds, f.free_stories_per_day,
                     f.post_daily_limit, f.free_friends_limit, 0, f.group_max_members, 1, 1, 0, False, False, 0)
    if tier == "plus":
        return Perks(max(f.free_active_chats + 3, 8), max(f.chat_history_hours * 2, 48), max(f.free_voice_seconds * 2, 120),
                     max(f.free_stories_per_day + 2, 5), max(f.post_daily_limit + 3, 8), 80, 0, f.group_max_members,
                     1, 2, 0, False, False, 20)
    if tier == "pro":
        return Perks(max(f.free_active_chats + 7, 12), max(f.chat_history_hours * 3, 72), max(f.free_voice_seconds * 3, 180),
                     max(f.free_stories_per_day + 5, 8), max(f.post_daily_limit + 5, 10), 150, 0, f.group_max_members,
                     2, 2, 5, False, False, 40)
    if tier == "premium":
        return Perks(p.premium_active_chats, p.chat_history_hours_premium, p.premium_voice_seconds,
                     p.premium_stories_per_day, p.post_daily_limit_premium, p.premium_friends_limit, p.premium_groups,
                     p.group_max_members, 2, 2, 10, False, False, 60)
    if tier == "premium_plus":
        return Perks(max(p.premium_active_chats + 10, 30), max(p.chat_history_hours_premium * 2, 240),
                     max(p.premium_voice_seconds + 150, 450), max(p.premium_stories_per_day + 5, 20),
                     max(p.post_daily_limit_premium + 5, 20), max(p.premium_friends_limit, 500), max(p.premium_groups, 15),
                     max(p.group_max_members, 6), 3, 3, 15, False, False, 80)
    if tier == "vip":
        return Perks(UNLIMITED, None, max(p.premium_voice_seconds * 2, 600), max(p.premium_stories_per_day * 2, 30),
                     max(p.post_daily_limit_premium * 2, 30), UNLIMITED, max(p.premium_groups * 2, 25),
                     max(p.group_max_members, 8), 4, 3, 20, False, True, 100)
    if tier == "vip_plus":
        return Perks(UNLIMITED, None, max(p.premium_voice_seconds * 3, 900), max(p.premium_stories_per_day * 3, 50),
                     max(p.post_daily_limit_premium * 3, 40), UNLIMITED, max(p.premium_groups * 5, 50),
                     max(p.group_max_members, 10), 5, 4, 30, True, True, 120)
    raise ValueError(tier)


def of(settings: Settings, user) -> Perks:
    return perks(settings, tier_of(user))


def history_hours(settings: Settings, user) -> int | None:
    return of(settings, user).history_hours


def overview(settings: Settings) -> list[dict]:
    """What the shop shows for every tier."""
    out = []
    for code in TIERS:
        x = perks(settings, code)
        out.append({
            "tier": code, "rank": RANK[code], "icon": ICONS[code],
            "chats": None if x.active_chats >= UNLIMITED else x.active_chats,
            "history_hours": x.history_hours, "voice_seconds": x.voice_seconds, "stories": x.stories,
            "posts": x.posts, "friends": None if x.friends >= UNLIMITED else x.friends, "groups": x.groups,
            "group_size": x.group_size, "spins": x.spins, "daily_x": x.daily_x, "gift_discount": x.gift_discount,
            "stickers_all": x.stickers_all, "idle_forever": x.idle_forever,
        })
    return out
