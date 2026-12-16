"""FastAPI app: serves the Mini App, its REST API and the chat WebSocket."""

from __future__ import annotations

import logging
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request, WebSocket
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core import plans, release
from app.core.config import Settings
from app.core.security import RateLimiter
from app.database.models import COMMUNITY_SECTIONS, REPORT_REASONS, User
from app.localization import SUPPORTED_LANGUAGES, public_strings, resolve_language
from app.services import admin_service, billing_service, media_service, rewards_service, user_service
from app.services.errors import ServiceError
from app.webapp.api import admin as admin_api
from app.webapp.api import campus as campus_api
from app.webapp.api import ask as ask_api
from app.webapp.api import mafia as mafia_api
from app.webapp.api import quests as quests_api
from app.webapp.api import content as content_api
from app.webapp.api import groups as groups_api
from app.webapp.api import shop as shop_api
from app.webapp.api import me as me_api
from app.webapp.api import social as social_api
from app.webapp.api import stories as stories_api
from app.webapp.api import support as support_api
from app.webapp.api.deps import Deps, iso, service_error_response
from app.webapp.auth import InitDataError, TelegramIdentity, validate_init_data
from app.webapp.hub import ChatHub

logger = logging.getLogger(__name__)
STATIC_DIR = Path(__file__).parent / "static"

CSP = (
    "default-src 'self'; "
    "script-src 'self' https://telegram.org; "
    "style-src 'self'; "
    "img-src 'self' data: blob: https://kiut.uz https://sam.kiut.uz https://nam.kiut.uz; "  # v21: KIUT news thumbnails
    "media-src 'self' data: blob:; "
    "connect-src 'self' ws: wss:; "
    "font-src 'self'; "
    "object-src 'none'; "
    "base-uri 'none'; "
    "form-action 'none'; "
    "frame-ancestors 'self' https://web.telegram.org https://*.telegram.org"
)


def make_authenticator(settings: Settings):
    token = settings.bot_token.get_secret_value()

    def authenticate(header: str) -> TelegramIdentity:
        scheme, _, value = header.partition(" ")
        if scheme == "tma":
            return validate_init_data(value, token, settings.init_data_max_age)
        if scheme == "dev" and settings.webapp_dev_mode and value.isdigit() and len(value) < 12:
            return TelegramIdentity(telegram_id=int(value), username=None, language_code=None, start_param=None)
        raise InitDataError("unsupported auth")

    return authenticate


class _NullNotifier:
    """Used when the app runs without a bot (tests, web-only dev server)."""

    bot = None

    def __getattr__(self, name):
        return lambda *args, **kwargs: None


class LanguageIn(BaseModel):
    lang: str


def _user_payload(user: User, settings: Settings) -> dict:
    role = admin_service.role_of(user, settings)
    return {
        "id": user.id,
        "language": user.language,
        "joined": iso(user.created_at),
        "chats": user.chats_count,
        "messages": user.messages_sent,
        "premium": user.has_premium(),
        "premium_until": iso(user.premium_until),
        "tier": plans.tier_of(user),  # v17
        "points": user.points,
        "registered": user.is_registered,
        "role": role,
        "staff": role != admin_service.ROLE_USER,
        # v21: narrow roles (organizer, university) open the admin panel but must not see moderator tools
        "perms": sorted(admin_service.PERMISSIONS.get(role, ())),
    }


def _ban_payload(user: User) -> dict | None:
    if not user.is_banned_now():
        return None
    return {"until": iso(user.ban_until), "reason": user.ban_reason or "-"}


def create_app(
    settings: Settings,
    session_factory: async_sessionmaker[AsyncSession],
    hub: ChatHub,
    limiter: RateLimiter,
    notifier=None,
) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    notifier = notifier or _NullNotifier()
    deps = Deps(settings, session_factory, hub, limiter, notifier, make_authenticator(settings))
    app.state.deps = deps
    # v24 Mafia: one engine for the Mini App game and the group games (the bot handlers reach it
    # as hub.mafia). A restart drops unfinished games; an open Mini App lobby comes back.
    from app.services.mafia_service import MafiaEngine

    if getattr(hub, "mafia", None) is None:
        hub.mafia = MafiaEngine(session_factory, settings, hub, notifier)
    app.state.mafia = hub.mafia
    app.router.add_event_handler("startup", hub.mafia.startup)
    app.router.add_event_handler("shutdown", hub.mafia.shutdown)

    # v24 protection: flood / failed-login limits per IP, body size, the error list for admins
    from app.core.guard import ERRORS, MAX_BODY, Guard, install_error_counter

    guard = getattr(hub, "guard", None) or Guard(settings.guard_requests_per_minute, settings.guard_auth_fails_per_minute,
                                                  settings.guard_block_minutes * 60)
    hub.guard = guard
    app.state.guard = guard
    install_error_counter()

    @app.middleware("http")
    async def protect(request: Request, call_next):
        path = request.url.path
        if not path.startswith(("/api/", "/media/")):
            return await call_next(request)  # the page and static files: cheap, cached by Telegram
        ip = request.client.host if request.client else None
        if guard.blocked(ip):
            return JSONResponse({"detail": "blocked"}, status_code=429, headers={"Retry-After": "600"})
        if not guard.hit(ip):
            return JSONResponse({"detail": "throttled"}, status_code=429, headers={"Retry-After": "600"})
        length = request.headers.get("content-length")
        if length is not None and (not length.isdigit() or int(length) > MAX_BODY):
            guard.too_big()
            return JSONResponse({"detail": "too_large"}, status_code=413)
        response = await call_next(request)
        if response.status_code == 401:
            guard.auth_failed(ip)
        return response

    app.state.errors = ERRORS

    # v24.2 the live voice room (app/webapp/voice.py)
    from app.webapp.voice import VoiceHub

    voice = VoiceHub(session_factory, settings, make_authenticator(settings), guard)
    app.state.voice = voice
    app.router.add_event_handler("shutdown", voice.shutdown)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = CSP
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        # v6: the microphone is allowed for this page only (voice messages).
        response.headers["Permissions-Policy"] = "camera=(), microphone=(self), geolocation=()"
        if request.url.path.startswith("/api/") or request.url.path == "/":
            response.headers["Cache-Control"] = "no-store"
        elif request.url.path.startswith("/static/"):
            # Telegram's in-app browser caches hard: always revalidate scripts and styles
            # (ETag / Last-Modified make the check cheap) so an update reaches every phone.
            response.headers["Cache-Control"] = "no-cache"
        return response

    @app.exception_handler(ServiceError)
    async def service_error(request: Request, exc: ServiceError):
        return service_error_response(exc)

    @app.get("/")
    async def index():
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/healthz")
    async def health():
        return {"ok": True, "online": hub.online_count()}

    async def _pay_referral(session: AsyncSession, user: User) -> None:
        qualified = await rewards_service.qualify_referral(session, settings, user)
        if qualified is None:
            return
        notifier.user(qualified.referrer.id, "notify_referral", points=qualified.points)
        for friends, days in qualified.milestones or []:
            # v8 invite milestone: a Premium gift (always sent: it is their reward).
            notifier.user(qualified.referrer.id, "notify_referral_milestone", force=True, friends=friends, days=days)

    @app.post("/api/bootstrap")
    async def bootstrap(ident: TelegramIdentity = Depends(deps.identity), session: AsyncSession = Depends(deps.session)):
        start_param = (ident.start_param or "")[:64] or None
        user, _ = await user_service.get_or_create(
            session,
            ident.telegram_id,
            ident.username,
            start_param,
            first_name=ident.first_name,
            last_name=ident.last_name,
            language=ident.language_code,
            is_premium=ident.is_premium,
            # Telegram always sends first_name; dev-mode identities carry none.
            sync_names=ident.first_name is not None,
        )
        await _pay_referral(session, user)  # a referral the daily cap held back earlier
        if user.language is None:
            # No language step: start in the Telegram app's language (uz / ru / en, else English).
            await user_service.set_language(session, user, user_service.start_language(ident.language_code))
        await user_service.touch_activity(session, user, via_bot=False)  # "last seen" for friends
        lang = user.language
        from app.services import profile_service

        own = profile_service.own_profile(await profile_service.get_profile(session, user.id), user)
        return {
            "user": _user_payload(user, settings),
            "profile": own,
            "design": await user_service.design_of(session, user),  # v10
            "lang": lang,
            "languages": list(SUPPORTED_LANGUAGES),
            "strings": public_strings(lang),
            "retention_days": settings.match_retention_days,
            "search_timeout_minutes": settings.search_timeout_minutes,
            "banned": _ban_payload(user),
            "online": hub.online_count(),
            "config": {
                "sections": list(COMMUNITY_SECTIONS),
                "reasons": list(REPORT_REASONS),
                "post_limit": settings.post_daily_limit,
                "post_limit_premium": settings.post_daily_limit_premium,
                "premoderation": settings.post_premoderation,
                # v9: chat history kept on the server for this many hours (free / Premium)
                "history_hours": settings.chat_history_hours,
                "history_hours_premium": settings.chat_history_hours_premium,
                "bot_username": settings.bot_username,
                "free_chats": settings.free_active_chats,
                "premium_chats": settings.premium_active_chats,
                "voice_seconds": plans.of(settings, user).voice_seconds,  # v17: by tier
                "history_hours_mine": plans.history_hours(settings, user),
                "chats_mine": plans.of(settings, user).active_chats,
                "tiers": [t for t in plans.TIERS],
                "tier_icons": plans.ICONS,
                "stake_min": 10, "stake_max": 1000,
                "free_voice_seconds": settings.free_voice_seconds,
                "premium_voice_seconds": settings.premium_voice_seconds,
                "welcome_days": settings.welcome_premium_days,
                "free_stories": settings.free_stories_per_day,
                "premium_stories": settings.premium_stories_per_day,
                "free_hourly_searches": settings.free_hourly_searches,
                "version": release.VERSION_LABEL,
            },
        }

    @app.get("/api/about")
    async def about(user: User = Depends(deps.user), session: AsyncSession = Depends(deps.session)):
        """v7 "About": version, what changed in every release, what is planned next."""
        from sqlalchemy import func, select

        users = await session.scalar(select(func.count(User.id)).where(User.terms_accepted_at.is_not(None)))
        return {
            **release.about(user.language or "en"),
            "stats": {"users": int(users or 0), "online": hub.online_count()},
        }

    @app.post("/api/language")
    async def set_language(
        body: LanguageIn, user: User = Depends(deps.user), session: AsyncSession = Depends(deps.session)
    ):
        if body.lang not in SUPPORTED_LANGUAGES:
            raise HTTPException(status_code=422, detail="language")
        await user_service.set_language(session, user, body.lang)
        return {"lang": body.lang, "strings": public_strings(body.lang), "user": _user_payload(user, settings)}

    @app.post("/api/accept-terms")
    async def accept_terms(user: User = Depends(deps.user), session: AsyncSession = Depends(deps.session)):
        if user.language is None:
            raise HTTPException(status_code=409, detail="language_first")
        first_time = user.terms_accepted_at is None
        await user_service.accept_terms(session, user)
        welcome = 0
        if first_time:
            # v6: every new user gets a few days of Premium (once per Telegram account).
            welcome = await billing_service.grant_welcome(session, settings, user)
            if welcome:
                notifier.user(user.id, "notify_welcome_premium", force=True, days=welcome)
            # v8: the friend who invited them is rewarded right away.
            await _pay_referral(session, user)
        return {"user": _user_payload(user, settings), "welcome_days": welcome}

    @app.get("/api/profile")
    async def profile(user: User = Depends(deps.user), session: AsyncSession = Depends(deps.session)):
        return {"user": _user_payload(user, settings), "banned": _ban_payload(user), "online": hub.online_count(),
                "design": await user_service.design_of(session, user)}

    @app.post("/api/delete")
    async def delete_me(user: User = Depends(deps.user), session: AsyncSession = Depends(deps.session)):
        if user.is_banned_now():
            raise HTTPException(status_code=403, detail="banned")
        await hub.on_user_removed(user.id, banned=False)
        await media_service.delete_user_media(session, settings, user.id)
        await user_service.delete_user(session, user)
        return {"ok": True}

    @app.get("/media/{folder}/{name}")
    async def media(folder: str, name: str):
        """Uploaded profile photos, stories and (v9) chat photos / voice messages.
        Random 24-character file names; chat files are deleted after 1-5 days."""
        path = media_service.media_file(settings, folder, name)
        if path is None:
            raise HTTPException(status_code=404, detail="not_found")
        cache = "private, max-age=86400" if folder in media_service.PRIVATE_FOLDERS else "public, max-age=86400"
        return FileResponse(path, media_type=media_service.media_type(name),
                            headers={"Cache-Control": cache, "X-Content-Type-Options": "nosniff"})

    # v21: the dating section is switched off by default (owner's decision, DATING_ENABLED=false).
    # app/webapp/api/dating.py and the dating tables are kept untouched, so it can come back
    # without losing anyone's profile.
    modules = [me_api, content_api, admin_api, social_api, stories_api, support_api, groups_api, shop_api, campus_api, quests_api,
               mafia_api, ask_api]
    if settings.dating_enabled:
        from app.webapp.api import dating as dating_api

        modules.append(dating_api)
    for module in modules:
        app.include_router(module.build(deps))

    @app.websocket("/ws")
    async def websocket(ws: WebSocket):
        ip = ws.client.host if ws.client else None
        if guard.blocked(ip) or not guard.hit(ip):
            await ws.close(code=1008)  # policy violation: this address is blocked for a while
            return
        await hub.serve(ws)

    @app.websocket("/ws/voice")
    async def voice_socket(ws: WebSocket):
        ip = ws.client.host if ws.client else None
        if guard.blocked(ip) or not guard.hit(ip):
            await ws.close(code=1008)
            return
        await voice.serve(ws)

    @app.get("/api/voiceroom")
    async def voice_summary(user: User = Depends(deps.member)):
        return voice.summary()

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception):
        logger.exception("unhandled API error on %s", request.url.path)
        return JSONResponse({"detail": "error"}, status_code=500)

    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    return app
