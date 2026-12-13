"""Shared FastAPI dependencies for the Mini App API."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from fastapi import Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.security import RateLimiter
from app.database.models import User
from app.database.repositories import user_repo
from app.services import admin_service
from app.services.errors import ServiceError
from app.webapp.auth import InitDataError, TelegramIdentity
from app.webapp.hub import ChatHub

API_RATE_LIMIT = 60  # requests per RATE_LIMIT_WINDOW_SECONDS per user


@dataclass
class Deps:
    settings: Settings
    session_factory: async_sessionmaker[AsyncSession]
    hub: ChatHub
    limiter: RateLimiter
    notifier: Any
    authenticate: Callable[[str], TelegramIdentity]
    session: Callable = None  # type: ignore[assignment]
    identity: Callable = None  # type: ignore[assignment]
    user: Callable = None  # type: ignore[assignment]
    member: Callable = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        sf, settings, limiter, authenticate = self.session_factory, self.settings, self.limiter, self.authenticate

        async def get_session():
            async with sf() as session:
                yield session

        async def identity(request: Request) -> TelegramIdentity:
            try:
                ident = authenticate(request.headers.get("Authorization", ""))
            except InitDataError:
                raise HTTPException(status_code=401, detail="auth")
            if not await limiter.hit(f"api:{ident.telegram_id}", API_RATE_LIMIT, settings.rate_limit_window_seconds):
                raise HTTPException(status_code=429, detail="throttled")
            return ident

        async def current_user(
            ident: TelegramIdentity = Depends(identity), session: AsyncSession = Depends(get_session)
        ) -> User:
            user = await user_repo.get_by_telegram_id(session, ident.telegram_id)
            if user is None:
                raise HTTPException(status_code=404, detail="not_found")
            return user

        async def member(user: User = Depends(current_user)) -> User:
            """Registered (language + rules accepted) and not banned."""
            if not user.is_registered:
                raise HTTPException(status_code=403, detail="not_registered")
            if user.is_banned_now():
                raise HTTPException(status_code=403, detail="banned")
            return user

        self.session = get_session
        self.identity = identity
        self.user = current_user
        self.member = member
        self._staff_cache: dict[str, Callable] = {}

    def staff(self, perm: str) -> Callable:
        """Dependency: a member with admin permission `perm`."""
        if perm not in self._staff_cache:
            settings = self.settings
            member = self.member

            async def staff_user(user: User = Depends(member)) -> User:
                if not admin_service.can(user, settings, perm):
                    raise HTTPException(status_code=403, detail="forbidden")
                return user

            self._staff_cache[perm] = staff_user
        return self._staff_cache[perm]


def service_error_response(exc: ServiceError) -> JSONResponse:
    return JSONResponse({"detail": exc.code}, status_code=exc.status)


def iso(value) -> str | None:
    return value.isoformat() if value is not None else None
