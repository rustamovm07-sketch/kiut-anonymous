"""Runs the Telegram bot and the Mini App web server in one asyncio process."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from datetime import timedelta

import uvicorn
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.base import BaseStorage
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BotCommand, BotCommandScopeAllGroupChats, MenuButtonWebApp, WebAppInfo
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.bot.handlers import get_routers
from app.bot.middlewares.db import DbSessionMiddleware
from app.bot.middlewares.throttling import ThrottlingMiddleware
from app.bot.middlewares.user import UserMiddleware
from app.bot.notifier import Notifier
from app.core.config import Settings
from app.core.security import MemoryRateLimiter, RateLimiter, RedisRateLimiter
from app.database.base import create_engine, create_session_factory
from app.localization import SUPPORTED_LANGUAGES, t
from app.services import admin_service, moderation_service
from app.webapp.hub import ChatHub
from app.webapp.server import create_app, make_authenticator

logger = logging.getLogger(__name__)

QUEUE_CHECK_INTERVAL = 60
CLEANUP_INTERVAL = 6 * 60 * 60
JOBS_INTERVAL = 10 * 60
_BACKGROUND: set = set()  # strong references to fire-and-forget tasks (v21 news refresh)


def build_dispatcher(
    settings: Settings,
    session_factory: async_sessionmaker[AsyncSession],
    storage: BaseStorage,
    limiter: RateLimiter,
    hub: ChatHub | None = None,
    notifier: Notifier | None = None,
) -> Dispatcher:
    dp = Dispatcher(storage=storage)
    dp["hub"] = hub
    dp["notifier"] = notifier

    throttling = ThrottlingMiddleware(
        limiter,
        message_limit=settings.rate_limit_messages,
        callback_limit=settings.rate_limit_callbacks,
        window=settings.rate_limit_window_seconds,
    )
    db = DbSessionMiddleware(session_factory)
    user_mw = UserMiddleware()
    for observer in (dp.message, dp.callback_query):
        observer.outer_middleware(throttling)
        observer.outer_middleware(db)
        observer.outer_middleware(user_mw)
    dp.pre_checkout_query.outer_middleware(db)
    # v8: the bot joining / leaving groups and inline mode (@bot in any chat).
    dp.my_chat_member.outer_middleware(db)
    dp.inline_query.outer_middleware(throttling)  # v22 (audit): inline queries were not rate limited
    dp.inline_query.outer_middleware(db)

    dp.include_routers(*get_routers())
    return dp


async def setup_bot_ui(bot: Bot, settings: Settings) -> None:
    def commands(lang: str) -> list[BotCommand]:
        return [
            BotCommand(command=name, description=t(lang, f"cmd_{name}"))
            for name in ("start", "ask", "mafia", "bonus", "today", "week", "deadlines", "attendance", "news", "events", "help",
                         "faq", "contact", "settings", "about", "rules", "privacy")
        ]

    def group_commands(lang: str) -> list[BotCommand]:
        return [
            BotCommand(command=name, description=t(lang, f"cmd_group_{name}"))
            for name in ("mafia", "mafia_top", "mafia_next", "mafia_stop", "anon", "poll", "top", "kiut")
        ]

    for lang in SUPPORTED_LANGUAGES:
        await bot.set_my_commands(commands(lang), language_code=lang)
        # v8: the "/" menu inside groups
        await bot.set_my_commands(group_commands(lang), scope=BotCommandScopeAllGroupChats(), language_code=lang)
    await bot.set_my_commands(commands("uz"))
    await bot.set_my_commands(group_commands("uz"), scope=BotCommandScopeAllGroupChats())
    # v22: ADMIN_IDS also see /admin (the staff panel) in their "/" menu.
    from aiogram.types import BotCommandScopeChat

    for admin_id in settings.admin_id_set:
        try:
            await bot.set_my_commands([BotCommand(command="admin", description=t("uz", "cmd_admin"))] + commands("uz"),
                                      scope=BotCommandScopeChat(chat_id=admin_id))
        except Exception as exc:  # the admin never opened the bot
            logger.debug("admin commands for %s skipped: %s", admin_id, exc)
    if settings.channel_id.strip():
        try:
            from app.services import channel_service

            await bot.get_chat(channel_service.chat_ref(settings))
        except Exception as exc:
            logger.warning("CHANNEL_ID is set but the bot cannot reach the channel (%s): add the bot as admin", exc)
    if settings.webapp_url:
        await bot.set_chat_menu_button(
            menu_button=MenuButtonWebApp(text="KIUT Anonymous", web_app=WebAppInfo(url=settings.webapp_url))
        )
    else:
        logger.warning("WEBAPP_URL is empty: the bot cannot open the Mini App (see README)")


async def maintenance_loop(
    hub: ChatHub, session_factory: async_sessionmaker[AsyncSession], settings: Settings, notifier: Notifier | None = None
) -> None:
    """Expire stale searches every minute, stories / idle chats / reminders every 10 min,
    delete old chat metadata every 6h. v6: "what's new" once per release."""
    from app.bot import engagement

    from app.services import news_service

    timeout = timedelta(minutes=settings.search_timeout_minutes)
    since_cleanup = CLEANUP_INTERVAL
    since_jobs = JOBS_INTERVAL
    news_every = settings.kiut_news_interval_minutes * 60
    since_news = news_every  # first fetch right after start
    announced = False
    while True:
        try:
            await hub.expire_searches(timeout)
            if getattr(hub, "mafia", None) is not None:
                await hub.mafia.sweep()  # v24: stale Mafia lobbies, finished rooms
            # v21: KIUT news from kiut.uz (in the background: a slow site must not hold the loop)
            if settings.kiut_news_enabled and since_news >= news_every:
                since_news = 0
                task = asyncio.create_task(news_service.refresh(session_factory), name="kiut-news")
                _BACKGROUND.add(task)
                task.add_done_callback(_BACKGROUND.discard)
            if notifier is not None and notifier.bot is not None:
                await engagement.event_reminders(notifier, session_factory)
                await engagement.planner_reminders(notifier, session_factory)  # v22 classes / deadlines
            if since_jobs >= JOBS_INTERVAL:
                since_jobs = 0
                await engagement.housekeeping(hub, session_factory, settings)
                if notifier is not None and notifier.bot is not None:
                    await engagement.premium_reminders(notifier, session_factory, settings)
                    await engagement.evening_digest(notifier, session_factory, settings)
                    # v8: streak reminders in the evening, best posts to the public channel.
                    await engagement.streak_reminders(notifier, session_factory, settings)
                    await engagement.channel_autopost(notifier.bot, session_factory, settings)
                    # v23: the daily "bonus quests are waiting" message (in the background, paced)
                    task = asyncio.create_task(engagement.quest_reminders(notifier, session_factory, settings),
                                               name="quest-reminders")
                    _BACKGROUND.add(task)
                    task.add_done_callback(_BACKGROUND.discard)
                    if not announced:
                        announced = True
                        # Runs in the background: thousands of messages must not block the loop.
                        asyncio.create_task(engagement.announce_release(notifier, session_factory, settings))
            if since_cleanup >= CLEANUP_INTERVAL:
                async with session_factory() as session:
                    deleted = await moderation_service.cleanup_old_matches(session, settings.match_retention_days)
                if deleted:
                    logger.info("retention cleanup removed %s old matches", deleted)
                since_cleanup = 0
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("maintenance loop failed")
        await asyncio.sleep(QUEUE_CHECK_INTERVAL)
        since_cleanup += QUEUE_CHECK_INTERVAL
        since_jobs += QUEUE_CHECK_INTERVAL
        since_news += QUEUE_CHECK_INTERVAL


class _Server(uvicorn.Server):
    """Let aiogram / asyncio.run handle Ctrl+C instead of uvicorn."""

    @contextlib.contextmanager
    def capture_signals(self):
        yield

    def install_signal_handlers(self) -> None:  # older uvicorn versions
        pass


async def _get_me_with_retry(bot: Bot, attempts: int = 6):
    """First request to Telegram, retried: a flaky network at startup must not kill the bot.

    Waits 1, 2, 4, 8, 16 s between tries; an invalid token (TelegramUnauthorizedError) is not retried."""
    from aiogram.exceptions import TelegramNetworkError

    for attempt in range(1, attempts + 1):
        try:
            return await bot.get_me()
        except TelegramNetworkError as exc:
            if attempt == attempts:
                raise
            delay = 2 ** (attempt - 1)
            logger.warning("cannot reach Telegram (%s), retry %s/%s in %ss", exc, attempt, attempts - 1, delay)
            await asyncio.sleep(delay)
    raise RuntimeError("unreachable")


async def run_bot(settings: Settings) -> None:
    engine = create_engine(settings.database_url)
    session_factory = create_session_factory(engine)

    redis = None
    if settings.redis_url:
        from aiogram.fsm.storage.redis import RedisStorage
        from redis.asyncio import Redis

        redis = Redis.from_url(settings.redis_url)
        await redis.ping()
        storage: BaseStorage = RedisStorage(redis=redis)
        limiter: RateLimiter = RedisRateLimiter(redis)
        logger.info("using Redis for FSM storage and rate limiting")
    else:
        storage = MemoryStorage()
        limiter = MemoryRateLimiter()
        logger.info("REDIS_URL is empty: using in-memory storage (single process only)")

    bot = Bot(token=settings.bot_token.get_secret_value(), default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    notifier = Notifier(bot, session_factory, settings)
    hub = ChatHub(session_factory, settings, limiter, make_authenticator(settings))
    hub.bot = bot
    hub.notifier = notifier
    await hub.startup()
    async with session_factory() as session:
        await admin_service.fail_stale_broadcasts(session)
        from app.services import gift_service

        await gift_service.interrupt_stale(session)  # v24: the admin continues it from the panel

    dp = build_dispatcher(settings, session_factory, storage, limiter, hub, notifier)
    web_app = create_app(settings, session_factory, hub, limiter, notifier)
    server = _Server(
        uvicorn.Config(
            web_app,
            host=settings.web_host,
            port=settings.web_port,
            log_config=None,
            access_log=False,
            proxy_headers=True,
            forwarded_allow_ips="127.0.0.1",
            ws_max_size=5 * 1024 * 1024,  # v6: a 5-minute Premium voice message is ~3.3 MB in base64
            ws_ping_interval=20,
            ws_ping_timeout=20,
            timeout_graceful_shutdown=5,  # open WebSockets do not hold a restart for long
            server_header=False,  # v24.2: do not tell the world which server software runs here
        )
    )

    me = await _get_me_with_retry(bot)
    logger.info("starting bot @%s, Mini App on http://%s:%s", me.username, settings.web_host, settings.web_port)
    if settings.webapp_dev_mode:
        logger.warning("WEBAPP_DEV_MODE is ON: open http://127.0.0.1:%s/?dev_user=1 (never use in production)", settings.web_port)
    await setup_bot_ui(bot, settings)

    tasks = [
        asyncio.create_task(server.serve(), name="web"),
        asyncio.create_task(dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types()), name="bot"),
        asyncio.create_task(maintenance_loop(hub, session_factory, settings, notifier), name="maintenance"),
    ]
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            if task.exception():
                logger.error("task %s crashed", task.get_name(), exc_info=task.exception())
    finally:
        server.should_exit = True
        with contextlib.suppress(Exception):
            await dp.stop_polling()
        # v23: let uvicorn finish its own shutdown (lifespan "shutdown", open sockets) instead of
        # cancelling it mid-way - cancelling printed a CancelledError traceback on every restart.
        web = tasks[0]
        with contextlib.suppress(Exception, asyncio.TimeoutError):
            await asyncio.wait({web}, timeout=8)
        for task in tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await hub.shutdown()
        with contextlib.suppress(Exception):
            await asyncio.wait_for(notifier.drain(), 5)
        await bot.session.close()
        await storage.close()
        if redis is not None:
            await redis.aclose()
        await engine.dispose()
        logger.info("stopped")
