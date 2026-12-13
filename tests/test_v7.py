"""v7: Telegram account data for admins, hourly search limit, online-first search,
admin profiles list, contact-the-team (support) in the app and in the bot."""

from __future__ import annotations

import asyncio
import json
import time
from datetime import timedelta
from types import SimpleNamespace
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient

from app.bot.keyboards import inline
from app.bot.middlewares.user import _is_support_event
from app.bot.notifier import support_staff_text
from app.core.config import Settings
from app.database.base import utcnow
from app.database.models import DailyUsage, SupportTicket
from app.database.repositories import user_repo
from app.services import profile_service, support_service, user_service
from app.services.errors import ServiceError
from app.webapp.auth import sign_init_data, validate_init_data
from tests.conftest import make_user
from tests.test_webapp import H, close, connect, make_web, register

ADMIN = 900
MOD = 901
TOKEN = "123456:TEST-TOKEN"


class Recorder:
    """Stands in for the bot Notifier."""

    def __init__(self):
        self.bot = None
        self.calls: list[tuple] = []

    def __getattr__(self, name):
        def record(*args, **kwargs):
            self.calls.append((name, *args))

        return record


def recv_until(sock, kind: str, limit: int = 12) -> dict:
    for _ in range(limit):
        msg = sock.receive_json()
        if msg.get("type") == kind:
            return msg
    raise AssertionError(f"{kind} not received")


def run(hub, fn):
    async def go():
        async with hub._sf() as session:
            return await fn(session)

    return asyncio.run(go())


@pytest.fixture
def staff_web(tmp_path):
    notifier = Recorder()
    app, hub = make_web(tmp_path, notifier, admin_ids=str(ADMIN))
    with TestClient(app) as client:
        yield client, hub, notifier


# ------------------------------------------------------------ Telegram identity

def test_init_data_carries_public_telegram_fields():
    now = int(time.time())
    user = {"id": 77, "first_name": "  Ali ", "last_name": "Valiyev", "username": "ali_v",
            "language_code": "uz", "is_premium": True}
    raw = sign_init_data({"auth_date": str(now), "user": json.dumps(user)}, TOKEN)
    ident = validate_init_data(raw, TOKEN, 3600, now=now)
    assert (ident.first_name, ident.last_name, ident.username, ident.is_premium) == ("Ali", "Valiyev", "ali_v", True)
    plain = sign_init_data({"auth_date": str(now), "user": json.dumps({"id": 78, "first_name": "B"})}, TOKEN)
    ident2 = validate_init_data(plain, TOKEN, 3600, now=now)
    assert ident2.last_name is None and ident2.is_premium is None


async def test_get_or_create_syncs_names_only_when_asked(session):
    user, created = await user_service.get_or_create(
        session, 5551, "nick", first_name="Ali", last_name="  Vali   Valiyev ", language="ru", is_premium=False,
        sync_names=True,
    )
    assert created and user.tg_first_name == "Ali" and user.tg_last_name == "Vali Valiyev" and user.tg_premium is False
    # a call without Telegram data (dev mode, old callers) keeps what we know
    same, created = await user_service.get_or_create(session, 5551, "nick")
    assert not created and same.tg_first_name == "Ali"
    # the person removed their last name in Telegram
    same, _ = await user_service.get_or_create(session, 5551, "nick2", first_name="Ali", sync_names=True)
    assert same.tg_last_name is None and same.username == "nick2"


# ------------------------------------------------------------ hourly search limit

async def test_hourly_search_limit_resets_every_hour(session):
    settings = Settings(bot_token=TOKEN, free_hourly_searches=3, free_daily_searches=40)
    user = await make_user(session)
    for _ in range(3):
        assert await profile_service.consume(session, settings, user, "searches")
    assert not await profile_service.consume(session, settings, user, "searches")
    info = await profile_service.limits(session, settings, user)
    assert info["hour_searches_used"] == 3 and info["searches_left"] == 0 and info["searches_reset_at"]
    # a new clock hour: the counter starts again (the daily total keeps counting)
    row = await profile_service.usage_today(session, user.id)
    row.search_hour = "2000-01-01T00"
    await session.commit()
    assert await profile_service.consume(session, settings, user, "searches")
    row = await profile_service.usage_today(session, user.id)
    assert row.hour_searches == 1 and row.searches == 4
    # Premium: unlimited
    user.is_premium = True
    user.premium_until = utcnow() + timedelta(days=3)
    await session.commit()
    for _ in range(10):
        assert await profile_service.consume(session, settings, user, "searches")
    assert (await profile_service.limits(session, settings, user))["searches_left"] is None


async def test_daily_cap_still_applies_to_free_users(session):
    settings = Settings(bot_token=TOKEN, free_hourly_searches=10, free_daily_searches=2)
    user = await make_user(session)
    assert await profile_service.consume(session, settings, user, "searches")
    assert await profile_service.consume(session, settings, user, "searches")
    assert not await profile_service.consume(session, settings, user, "searches")


def test_hour_key_is_tashkent_time():
    from datetime import datetime, timezone

    moment = datetime(2026, 12, 7, 19, 30, tzinfo=timezone.utc)  # 00:30 next day in Tashkent
    assert profile_service.hour_key(moment) == "2026-12-08T00"
    assert profile_service.next_hour_reset(moment) == datetime(2026, 12, 7, 20, 0, tzinfo=timezone.utc)


# ------------------------------------------------------------ online first

def test_search_prefers_online_people_over_offline_queue(tmp_path):
    app, hub = make_web(tmp_path, open_search=True, free_active_chats=3)
    with TestClient(app) as client:
        # 2 searches while alone, then closes the app: still in the queue (background search)
        register(client, 2)
        cb, b, _ = connect(client, 2)
        b.send_json({"type": "search"})
        recv_until(b, "searching")
        close(cb)
        register(client, 1)
        register(client, 3)
        # 3 has the app open but is not searching
        cc, c, _ = connect(client, 3)
        ca, a, _ = connect(client, 1)
        a.send_json({"type": "search"})
        ma = recv_until(a, "matched")
        three = run(hub, lambda s: user_repo.get_by_telegram_id(s, 3)).id
        two = run(hub, lambda s: user_repo.get_by_telegram_id(s, 2)).id
        assert ma["partner"]["id"] == three
        assert recv_until(c, "matched")["incoming"] is True
        # 2 keeps waiting in the queue for someone else
        assert two in hub._queued
        close(ca, cc)


def test_queue_still_matches_offline_searcher_when_nobody_is_online(tmp_path):
    app, hub = make_web(tmp_path, open_search=True)
    with TestClient(app) as client:
        register(client, 2)
        cb, b, _ = connect(client, 2)
        b.send_json({"type": "search"})
        recv_until(b, "searching")
        close(cb)
        register(client, 1)
        ca, a, _ = connect(client, 1)
        a.send_json({"type": "search"})
        ma = recv_until(a, "matched")
        assert ma["partner"]["id"] == run(hub, lambda s: user_repo.get_by_telegram_id(s, 2)).id
        # The hub is still telling the offline partner (database work): leaving now would cancel
        # it mid-query and the test client's shutdown can hang on the half-closed connection.
        time.sleep(0.4)
        close(ca)


def test_online_list_shows_people_without_a_profile(tmp_path):
    app, hub = make_web(tmp_path)
    with TestClient(app) as client:
        for uid in (1, 2, 3):
            register(client, uid)
        client.put("/api/me/profile", headers=H(3), json={"nickname": "Hidden", "visible_online": False})
        ca, a, _ = connect(client, 1)
        cb, b, _ = connect(client, 2)  # never opened the profile editor
        cc, c, _ = connect(client, 3)
        items = client.get("/api/people/online", headers=H(1)).json()["items"]
        two = run(hub, lambda s: user_repo.get_by_telegram_id(s, 2)).id
        assert [p["id"] for p in items] == [two] and items[0]["nickname"] is None
        close(ca, cb, cc)


# ------------------------------------------------------------ admin profiles

def _set_names(hub, telegram_id, first, last=None):
    async def fn(session):
        user = await user_repo.get_by_telegram_id(session, telegram_id)
        user.tg_first_name, user.tg_last_name, user.username = first, last, f"user{telegram_id}"
        await session.commit()

    run(hub, fn)


def test_admin_sees_every_profile_with_telegram_data(staff_web):
    client, hub, _ = staff_web
    for uid in range(1, 8):
        register(client, uid)
    register(client, ADMIN)
    _set_names(hub, 3, "Dilnoza", "Karimova")
    client.put("/api/me/profile", headers=H(4), json={"nickname": "NightOwl"})
    page = client.get("/api/admin/users", headers=H(ADMIN)).json()
    assert page["total"] == 8 and len(page["items"]) == 8 and page["next"] is None
    row = next(u for u in page["items"] if u["telegram_id"] == 3)
    assert row["telegram"]["full_name"] == "Dilnoza Karimova" and row["username"] == "user3"
    # search by Telegram name, by nickname, by Telegram ID
    found = client.get("/api/admin/users?q=" + quote("karim"), headers=H(ADMIN)).json()["items"]
    assert [u["telegram_id"] for u in found] == [3]
    found = client.get("/api/admin/users?q=night", headers=H(ADMIN)).json()["items"]
    assert [u["profile"]["nickname"] for u in found] == ["NightOwl"]
    assert [u["telegram_id"] for u in client.get("/api/admin/users?q=5", headers=H(ADMIN)).json()["items"]] == [5]
    # a LIKE wildcard in the query is just a character
    assert client.get("/api/admin/users?q=" + quote("%"), headers=H(ADMIN)).json()["total"] == 0
    # filters
    assert client.get("/api/admin/users?filter=profile", headers=H(ADMIN)).json()["total"] == 1
    assert client.get("/api/admin/users?filter=online", headers=H(ADMIN)).json()["total"] == 0
    ca, a, _ = connect(client, 2)
    online = client.get("/api/admin/users?filter=online", headers=H(ADMIN)).json()
    assert [u["telegram_id"] for u in online["items"]] == [2] and online["items"][0]["presence"] == "online"
    close(ca)
    # details: Telegram block, profile block, referrals
    uid = row["id"]
    detail = client.get(f"/api/admin/users/{uid}", headers=H(ADMIN)).json()["user"]
    assert detail["telegram"]["first_name"] == "Dilnoza" and detail["referrals"] == 0
    # ordinary users never get this
    assert client.get("/api/admin/users", headers=H(1)).status_code == 403


def test_admin_users_paging(staff_web):
    client, hub, _ = staff_web
    register(client, ADMIN)

    async def many(session):
        for _ in range(35):
            await make_user(session)

    run(hub, many)
    first = client.get("/api/admin/users", headers=H(ADMIN)).json()
    assert first["total"] == 36 and len(first["items"]) == 30 and first["next"] == 30
    second = client.get("/api/admin/users?offset=30", headers=H(ADMIN)).json()
    assert len(second["items"]) == 6 and second["next"] is None
    assert not {u["id"] for u in first["items"]} & {u["id"] for u in second["items"]}


# ------------------------------------------------------------ support

def test_support_flow_in_the_app(staff_web):
    client, hub, notifier = staff_web
    register(client, 1)
    register(client, 2)
    register(client, ADMIN)
    assert client.post("/api/support", headers=H(1), json={"kind": "bug", "text": "hi"}).status_code == 400
    r = client.post("/api/support", headers=H(1), json={"kind": "bug", "text": "Stories do not open on my phone"})
    assert r.status_code == 200
    ticket = r.json()["ticket"]
    assert ticket["status"] == "open" and ticket["kind"] == "bug"
    assert ("support_new", ticket["id"]) in notifier.calls
    # unknown topics become "other"
    other = client.post("/api/support", headers=H(1), json={"kind": "hack", "text": "Something else here"}).json()
    assert other["ticket"]["kind"] == "other"
    # staff inbox + badge
    assert client.get("/api/admin/counts", headers=H(ADMIN)).json()["support"] == 2
    inbox = client.get("/api/admin/support", headers=H(ADMIN)).json()
    assert inbox["total"] == 2 and inbox["items"][0]["user"]["telegram_id"] == 1
    assert client.get("/api/admin/support", headers=H(2)).status_code == 403
    # answer: the author sees it, the bot delivers it
    ans = client.post(f"/api/admin/support/{ticket['id']}/answer", headers=H(ADMIN), json={"text": "Fixed, update the app"})
    assert ans.json()["ticket"]["status"] == "answered"
    assert ("support_answer", ticket["id"]) in notifier.calls
    mine = client.get("/api/support", headers=H(1)).json()["items"]
    answered = next(t for t in mine if t["id"] == ticket["id"])
    assert answered["answer"] == "Fixed, update the app" and "answered_by" not in answered
    # someone else's messages are not visible
    assert client.get("/api/support", headers=H(2)).json()["items"] == []
    # close / reopen
    assert client.post(f"/api/admin/support/{ticket['id']}/close", headers=H(ADMIN), json={}).json()["ticket"]["status"] == "closed"
    assert client.get("/api/admin/support?status=closed", headers=H(ADMIN)).json()["total"] == 1
    assert client.post(f"/api/admin/support/{ticket['id']}/reopen", headers=H(ADMIN), json={}).json()["ticket"]["status"] == "answered"
    assert client.get("/api/admin/counts", headers=H(ADMIN)).json()["support"] == 1


async def test_support_limits(session):
    user = await make_user(session)
    for i in range(support_service.OPEN_LIMIT):
        await support_service.create_ticket(session, user, "question", f"Question number {i}")
    with pytest.raises(ServiceError) as err:
        await support_service.create_ticket(session, user, "question", "One more question")
    assert err.value.code == "support_open_limit"
    # answered ones do not block, but the daily cap does
    for t in await support_service.my_tickets(session, user):
        await support_service.answer_ticket(session, 1, t.id, "ok")
    for i in range(support_service.DAILY_LIMIT - support_service.OPEN_LIMIT):
        await support_service.create_ticket(session, user, "other", f"Another message {i}")
    with pytest.raises(ServiceError) as err:
        await support_service.create_ticket(session, user, "other", "Too many today")
    assert err.value.code == "support_limit"


async def test_support_ticket_is_removed_with_the_account(session):
    user = await make_user(session)
    ticket = await support_service.create_ticket(session, user, "complaint", "Someone was rude to me")
    ticket_id = ticket.id
    await user_service.delete_user(session, user)
    session.expire_all()
    assert await session.get(SupportTicket, ticket_id) is None


async def test_staff_text_shows_who_wrote(session):
    user = await make_user(session, username="ali_v", tg_first_name="Ali", tg_last_name="<b>")
    ticket = await support_service.create_ticket(session, user, "suggestion", "Add dark <script> mode")
    text = support_staff_text("uz", ticket, user)
    assert "@ali_v" in text and f"<code>{user.telegram_id}</code>" in text
    assert "&lt;script&gt;" in text and "&lt;b&gt;" in text and "Taklif" in text


# ------------------------------------------------------------ bot menu

def _buttons(markup):
    return [b for row in markup.inline_keyboard for b in row]


def test_bot_main_menu_buttons():
    markup = inline.main_menu("uz", "https://example.org/app")
    buttons = _buttons(markup)
    assert buttons[0].web_app.url == "https://example.org/app"
    datas = {b.callback_data for b in buttons if b.callback_data}
    assert {"m:help", "m:settings", "m:contact"} <= datas
    # v22: rules, privacy and premium moved into the help screen
    help_buttons = _buttons(inline.help_menu("uz", "https://example.org/app"))
    assert {"m:rules", "m:privacy", "m:home"} <= {b.callback_data for b in help_buttons if b.callback_data}
    premium = next(b for b in help_buttons if b.web_app and "go=premium" in b.web_app.url)
    assert premium.web_app.url == "https://example.org/app?go=premium"
    # without a Mini App URL the menu still works (no web_app buttons)
    assert all(b.web_app is None for b in _buttons(inline.main_menu("ru", "")))
    kinds = {b.callback_data for b in _buttons(inline.contact_kinds("en"))}
    assert "ct:complaint" in kinds and "ct:appeal" not in kinds and "ct:cancel" in kinds
    assert {b.callback_data for b in _buttons(inline.contact_kinds("en", banned=True))} == {"ct:appeal", "ct:cancel"}
    staff = {b.callback_data for b in _buttons(inline.support_staff("uz", 7))}
    assert staff == {"sup:a:7", "sup:c:7"}


def test_banned_people_can_still_appeal():
    from aiogram.types import CallbackQuery, Chat, Message
    from aiogram.types import User as TgUser

    tg = TgUser(id=1, is_bot=False, first_name="A")
    chat = Chat(id=1, type="private")

    def msg(text):
        return Message(message_id=1, date=utcnow(), chat=chat, from_user=tg, text=text)

    assert _is_support_event(msg("/contact"), {})
    assert _is_support_event(msg("/support@kiut_bot"), {})
    assert not _is_support_event(msg("hello"), {})
    assert _is_support_event(msg("please unban me"), {"raw_state": "ContactForm:text"})
    cb = CallbackQuery(id="1", from_user=tg, chat_instance="x", data="ct:appeal")
    assert _is_support_event(cb, {})
    assert not _is_support_event(CallbackQuery(id="2", from_user=tg, chat_instance="x", data="m:help"), {})


def test_v7_strings_exist_in_every_language():
    from app.localization import t

    for lang in ("uz", "ru", "en"):
        for key in ("bot_help", "bot_contact", "support_staff_new", "notify_support_answer", "app_support",
                    "app_admin_total_users", "app_limit_searches_hour", "cmd_contact", "btn_appeal"):
            assert t(lang, key, searches=4, chats=5, id=1, kind="k", source="s", who="w", text="t",
                     answer="a", question="q", n=1, time="10:00") != key
        assert "{" not in t(lang, "bot_help", searches=4, chats=5)


def test_about_page_and_version(tmp_path):
    from app.core import release

    app, _ = make_web(tmp_path)
    with TestClient(app) as client:
        boot = client.post("/api/bootstrap", headers=H(1), json={}).json()
        assert boot["config"]["version"] == release.VERSION_LABEL
        register(client, 1, "ru")
        data = client.get("/api/about", headers=H(1)).json()
        assert data["version"] == release.VERSION_LABEL and data["stats"]["users"] == 1
        assert data["changelog"][0]["version"] == release.VERSION_LABEL
        v7 = next(r for r in data["changelog"] if r["version"] == "7.0")
        assert v7["items"][0].startswith("Поиск")  # in the person's language
        assert {r["status"] for r in data["roadmap"]} <= {"next", "planned", "idea"}


def test_bot_about_text_in_every_language():
    from app.bot.handlers.menu import about_text
    from app.core import release

    for lang in ("uz", "ru", "en"):
        text = about_text(lang)
        assert release.VERSION_LABEL in text and "{" not in text and "about_status" not in text
    assert "m:about" in {b.callback_data for b in _buttons(inline.main_menu("uz", ""))}


_ = (SimpleNamespace, DailyUsage)
