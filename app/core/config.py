"""Application settings loaded from environment variables / .env file."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Telegram
    bot_token: SecretStr
    bot_username: str = "kiut_anonymous_bot"
    # Stored as raw string so that "1,2,3" works in .env; use `admin_id_set`.
    admin_ids: str = ""

    # Storage
    database_url: str = f"sqlite+aiosqlite:///{(BASE_DIR / 'data' / 'kiut.db').as_posix()}"
    redis_url: str = ""

    # Logging
    log_level: str = "INFO"
    log_dir: str = "logs"

    # Anti-flood
    rate_limit_messages: int = Field(default=20, ge=1)
    rate_limit_window_seconds: int = Field(default=10, ge=1)
    rate_limit_callbacks: int = Field(default=15, ge=1)

    # Anonymous chat
    search_timeout_minutes: int = Field(default=15, ge=1)
    chat_block_links: bool = True
    # A match found while one person had the app closed waits this long for them (bot notifies).
    match_wait_seconds: int = Field(default=180, ge=10)
    # Free plan limits (Premium: unlimited searches/invites, bigger friend list).
    free_daily_searches: int = Field(default=40, ge=1)
    # v7: free plan searches per clock hour (Tashkent time); Premium is unlimited.
    free_hourly_searches: int = Field(default=4, ge=1)
    free_daily_invites: int = Field(default=3, ge=0)
    free_friends_limit: int = Field(default=20, ge=1)
    premium_friends_limit: int = Field(default=300, ge=1)
    # "Someone is searching" bot alert: at most once per user per this many minutes.
    search_alert_cooldown_minutes: int = Field(default=30, ge=1)
    # v6: several chats at once (Premium: more), idle chats end by themselves.
    free_active_chats: int = Field(default=5, ge=1)
    premium_active_chats: int = Field(default=20, ge=1)
    chat_idle_hours: int = Field(default=24, ge=1)
    # v9: chat history kept on the server (then deleted with its photos / voice files)
    chat_history_hours: int = Field(default=24, ge=1, le=720)
    chat_history_hours_premium: int = Field(default=120, ge=1, le=720)
    # v10.5 group chats with friends: only Premium people create them (friends they add may be
    # on the free plan). People in one group (creator included); groups one person may create.
    group_max_members: int = Field(default=4, ge=2, le=10)
    premium_groups: int = Field(default=10, ge=1)
    # v6 open search: when nobody else is searching, the searcher is matched with someone who
    # joined the bot (online first). Offline people get at most this many such chats per day.
    open_search: bool = True
    open_chat_daily_cap: int = Field(default=3, ge=0)
    # v6 voice messages: longest recording in seconds.
    free_voice_seconds: int = Field(default=60, ge=5)
    premium_voice_seconds: int = Field(default=300, ge=5)
    # v6 stories (24h photos): how many a user may post per day.
    free_stories_per_day: int = Field(default=3, ge=1)
    premium_stories_per_day: int = Field(default=15, ge=1)
    # Uploaded profile photos and stories (relative paths are inside the project folder).
    media_dir: str = "data/media"

    # Moderation
    auto_ban_report_threshold: int = Field(default=5, ge=2)
    auto_ban_hours: int = Field(default=24, ge=1)

    # Retention
    match_retention_days: int = Field(default=90, ge=1)

    # Mini App (web server inside the same process as the bot)
    webapp_url: str = ""  # public HTTPS URL, e.g. https://xxxx.trycloudflare.com
    web_host: str = "127.0.0.1"
    web_port: int = Field(default=8080, ge=1, le=65535)
    init_data_max_age: int = Field(default=86400, ge=60)  # seconds
    # Local testing in a normal browser without Telegram (?dev_user=1).
    # Only allowed when the server listens on localhost.
    webapp_dev_mode: bool = False
    chat_reconnect_grace_seconds: int = Field(default=60, ge=5)
    # v24 protection (app/core/guard.py): per IP and minute; a university Wi-Fi shares one address
    guard_requests_per_minute: int = Field(default=2400, ge=60)
    guard_auth_fails_per_minute: int = Field(default=60, ge=5)
    guard_block_minutes: int = Field(default=15, ge=1, le=1440)
    backup_dir: str = "/opt/kiut/backups"  # shown in the admin "Security" section (read only)

    # v21: the dating section is hidden; its code and data stay. true = the /api/dating endpoints come back
    # (the Mini App no longer shows a dating tab either way).
    dating_enabled: bool = False

    # v21 campus: headlines from kiut.uz (public news pages), refreshed in the background.
    kiut_news_enabled: bool = True
    kiut_news_interval_minutes: int = Field(default=30, ge=10, le=1440)

    # Community
    post_daily_limit: int = Field(default=5, ge=1)
    post_daily_limit_premium: int = Field(default=15, ge=1)
    content_auto_hide_reports: int = Field(default=3, ge=1)
    # v8: false = posts and polls are published at once (reports still hide them);
    # true = staff approve every post first (the old behaviour).
    post_premoderation: bool = False

    # Rewards
    referral_bonus_points: int = Field(default=100, ge=0)
    referral_daily_cap: int = Field(default=20, ge=1)  # anti-fraud: max rewarded invites per day
    # v10: Premium is worth more (designs are Premium now), so it costs more points.
    points_premium_cost: int = Field(default=400, ge=1)
    points_premium_days: int = Field(default=7, ge=1)
    # v8: Premium gifts for invite milestones, "friends:days" pairs (qualified invites only).
    referral_milestones: str = "1:1,3:3,5:7,10:30"

    # v8 chat streaks 🔥 (both people write every day). Evening reminder (Tashkent hour) before one ends.
    chat_streaks: bool = True
    streak_reminder_hour: int = Field(default=20, ge=0, le=23)

    # v8 groups: anonymous messages a person may send to one group per day.
    group_anon_daily_limit: int = Field(default=5, ge=1)

    # v8 public channel: the best approved posts are posted automatically.
    # CHANNEL_ID is @username or -100... id; the bot must be an admin of the channel. Empty = off.
    channel_id: str = ""
    channel_language: str = "uz"
    channel_post_interval_hours: int = Field(default=4, ge=1)
    channel_min_score: int = Field(default=3, ge=0)  # likes + 2 x comments
    channel_start_hour: int = Field(default=9, ge=0, le=23)
    channel_end_hour: int = Field(default=22, ge=0, le=23)

    # Premium (Telegram Payments). Stars need no extra setup.
    premium_days: int = Field(default=30, ge=1)
    premium_stars_price: int = Field(default=50, ge=1)
    # Card payments (Payme / Click) via a provider token from @BotFather -> Payments.
    payment_provider_token: SecretStr = SecretStr("")
    payment_provider_name: str = "payme"  # payme | click (label only)
    premium_price_uzs: int = Field(default=7500, ge=1000)
    # v6: free Premium days for every new user (0 = off). Given once per Telegram account.
    welcome_premium_days: int = Field(default=3, ge=0)  # v10: was 7

    # Broadcast speed (Telegram allows ~30 messages/second)
    broadcast_rate_per_second: int = Field(default=25, ge=1, le=30)

    @field_validator("payment_provider_name")
    @classmethod
    def _provider_name(cls, value: str) -> str:
        value = value.strip().lower()
        if value not in {"payme", "click"}:
            raise ValueError("PAYMENT_PROVIDER_NAME must be payme or click")
        return value

    @property
    def card_payments_enabled(self) -> bool:
        return bool(self.payment_provider_token.get_secret_value().strip())

    @field_validator("webapp_url")
    @classmethod
    def _validate_webapp_url(cls, value: str) -> str:
        value = value.strip().rstrip("/")
        if value and not value.startswith("https://"):
            raise ValueError("WEBAPP_URL must start with https:// (Telegram requires HTTPS)")
        return value

    @model_validator(mode="after")
    def _dev_mode_only_on_localhost(self) -> "Settings":
        if self.webapp_dev_mode and self.web_host not in {"127.0.0.1", "localhost"}:
            raise ValueError("WEBAPP_DEV_MODE=true is allowed only with WEB_HOST=127.0.0.1")
        return self

    @field_validator("referral_milestones")
    @classmethod
    def _validate_milestones(cls, value: str) -> str:
        for part in value.split(","):
            part = part.strip()
            if not part:
                continue
            friends, _, days = part.partition(":")
            if not (friends.strip().isdigit() and days.strip().isdigit() and int(friends) > 0 and int(days) > 0):
                raise ValueError(f"REFERRAL_MILESTONES must look like 1:1,3:3,5:7 - got {part!r}")
        return value

    @property
    def referral_milestone_list(self) -> list[tuple[int, int]]:
        """[(friends, premium days)] sorted by friends."""
        pairs = {}
        for part in self.referral_milestones.split(","):
            friends, _, days = part.strip().partition(":")
            if friends.strip().isdigit() and days.strip().isdigit():
                pairs[int(friends)] = int(days)
        return sorted(pairs.items())

    @field_validator("channel_language")
    @classmethod
    def _channel_language(cls, value: str) -> str:
        value = value.strip().lower()
        return value if value in {"uz", "ru", "en"} else "uz"

    @field_validator("log_level")
    @classmethod
    def _upper_level(cls, value: str) -> str:
        return value.upper()

    @field_validator("bot_username")
    @classmethod
    def _strip_at(cls, value: str) -> str:
        return value.lstrip("@")

    @field_validator("admin_ids")
    @classmethod
    def _validate_admin_ids(cls, value: str) -> str:
        for part in value.split(","):
            part = part.strip()
            if part and not part.lstrip("-").isdigit():
                raise ValueError(f"ADMIN_IDS must be comma separated numbers, got {part!r}")
        return value

    @property
    def admin_id_set(self) -> frozenset[int]:
        return frozenset(int(p) for p in self.admin_ids.split(",") if p.strip())

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")

    @property
    def log_path(self) -> Path:
        path = Path(self.log_dir)
        return path if path.is_absolute() else BASE_DIR / path

    @property
    def media_path(self) -> Path:
        path = Path(self.media_dir)
        return path if path.is_absolute() else BASE_DIR / path


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]


class _DatabaseOnlySettings(BaseSettings):
    """Used by Alembic so migrations do not require BOT_TOKEN."""

    model_config = SettingsConfigDict(env_file=BASE_DIR / ".env", env_file_encoding="utf-8", extra="ignore")
    database_url: str = Settings.model_fields["database_url"].default


def get_database_url() -> str:
    return _DatabaseOnlySettings().database_url
