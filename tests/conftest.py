import os

# Dummy settings for tests - must be set before app modules read them.
os.environ.setdefault("BOT_TOKEN", "123456:TEST-TOKEN")
os.environ.setdefault("ADMIN_IDS", "")

import pytest_asyncio  # noqa: E402

from app.database.base import create_engine, create_session_factory  # noqa: E402
from app.database.models import Base, User  # noqa: E402


@pytest_asyncio.fixture(autouse=True)
async def _detach_routers():
    """Module-level routers can belong to one Dispatcher at a time; tests build many."""
    from app.bot.handlers import get_routers

    yield
    for router in get_routers():
        router._parent_router = None


@pytest_asyncio.fixture
async def session_factory(tmp_path):
    engine = create_engine(f"sqlite+aiosqlite:///{(tmp_path / 'test.db').as_posix()}")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield create_session_factory(engine)
    await engine.dispose()


@pytest_asyncio.fixture
async def session(session_factory):
    async with session_factory() as s:
        yield s


_counter = iter(range(1000, 10_000_000))


async def make_user(session, **kwargs) -> User:
    from app.database.base import utcnow
    from app.services import user_service

    user, _ = await user_service.get_or_create(session, next(_counter), None)
    user.language = kwargs.pop("language", "uz")
    user.terms_accepted_at = utcnow()
    for key, value in kwargs.items():
        setattr(user, key, value)
    await session.commit()
    return user
