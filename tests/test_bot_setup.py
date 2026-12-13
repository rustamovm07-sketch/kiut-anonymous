"""Smoke test: the dispatcher, routers, filters and keyboards build without errors."""

from aiogram.fsm.storage.memory import MemoryStorage

from app.bot.keyboards import inline
from app.bot.keyboards.callbacks import AdminReportCB
from app.bot.main import build_dispatcher
from app.core.config import get_settings
from app.core.security import MemoryRateLimiter
from app.localization import SUPPORTED_LANGUAGES


def test_dispatcher_builds(session_factory):
    dp = build_dispatcher(get_settings(), session_factory, MemoryStorage(), MemoryRateLimiter())
    used = set(dp.resolve_used_update_types())
    assert {"message", "callback_query"} <= used


def test_keyboards_and_callback_size():
    for lang in SUPPORTED_LANGUAGES:
        assert inline.open_app(lang, "https://example.com").inline_keyboard[0][0].web_app.url == "https://example.com"
        assert inline.open_app(lang, "") is None
        inline.admin_report_actions(lang, 2**62)
    packed = AdminReportCB(report_id=2**62, action="dismiss").pack()
    assert len(packed.encode()) <= 64
