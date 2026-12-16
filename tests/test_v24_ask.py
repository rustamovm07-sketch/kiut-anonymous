"""v24.1 anonymous questions: personal links, sending with limits, blocks, answers, reports, the
referral through a link, the bot flow (/start q_..., "get your own link"), the app API, texts."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.services import ask_service
from app.services.errors import ServiceError
from tests.test_features_api import RecordingNotifier
from tests.test_webapp import H, make_web, register

ROOT = Path(__file__).resolve().parents[1]
LOCALES = {lang: json.loads((ROOT / "app/localization/locales" / f"{lang}.json").read_text(encoding="utf-8"))
           for lang in ("uz", "ru", "en")}


@pytest.mark.asyncio
async def test_links_send_limits_blocks_answers(session_factory):
    from app.core.config import Settings
    from tests.conftest import make_user

    settings = Settings(bot_token="123456:TEST-TOKEN", database_url="sqlite+aiosqlite://", bot_username="kiut_test_bot")
    async with session_factory() as s:
        owner, writer, other = await make_user(s), await make_user(s), await make_user(s)
        link = await ask_service.link_of(s, owner)
        assert ask_service.valid_token(link.token) and (await ask_service.link_of(s, owner)).token == link.token
        assert ask_service.bot_link(settings, link.token) == f"https://t.me/kiut_test_bot?start=q_{link.token}"

        with pytest.raises(ServiceError) as e:
            await ask_service.send(s, settings, owner, link.token, "o'zimga")
        assert e.value.code == "ask_self"
        with pytest.raises(ServiceError) as e:
            await ask_service.send(s, settings, writer, link.token, "yoz menga @spam_channel")
        assert e.value.code == "links_blocked"
        with pytest.raises(ServiceError) as e:
            await ask_service.send(s, settings, writer, "nosuch", "salom")
        assert e.value.code == "ask_off"

        msg, _ = await ask_service.send(s, settings, writer, link.token, "  Sen kimni yoqtirasan? 😏  ")
        assert msg.text == "Sen kimni yoqtirasan? 😏" and msg.sender_id == writer.id
        for i in range(ask_service.ASK_PER_OWNER_HOUR - 1):
            await ask_service.send(s, settings, writer, link.token, f"savol {i}")
        with pytest.raises(ServiceError) as e:  # anti-spam: per person and hour
            await ask_service.send(s, settings, writer, link.token, "yana")
        assert e.value.code == "ask_limit"

        box = await ask_service.inbox(s, settings, owner)
        assert box["new"] == ask_service.ASK_PER_OWNER_HOUR and box["received"] == ask_service.ASK_PER_OWNER_HOUR
        assert "sender" not in json.dumps(box)  # the writer is never in the owner's view
        await ask_service.mark_read(s, owner)
        assert await ask_service.new_count(s, owner.id) == 0

        answered = await ask_service.answer(s, owner, msg.id, "Hech kimni 🙂")
        assert answered.status == "answered" and answered.answer == "Hech kimni 🙂"
        with pytest.raises(ServiceError) as e:
            await ask_service.answer(s, owner, msg.id, "yana")
        assert e.value.code == "ask_answered"
        with pytest.raises(ServiceError) as e:  # nobody else can touch the owner's questions
            await ask_service.answer(s, other, msg.id, "x")
        assert e.value.code == "not_found"

        # block: the writer can't write any more, the owner still does not learn who it is
        second, _ = await ask_service.send(s, settings, other, link.token, "salom")
        await ask_service.block(s, owner, second.id)
        with pytest.raises(ServiceError) as e:
            await ask_service.send(s, settings, other, link.token, "yana salom")
        assert e.value.code == "ask_blocked"
        reported = await ask_service.report(s, owner, msg.id)
        assert reported.reported and reported.status == "hidden"
        assert all(i["id"] not in (msg.id, second.id) for i in (await ask_service.inbox(s, settings, owner))["items"])

        await ask_service.set_enabled(s, owner, False)
        with pytest.raises(ServiceError) as e:
            await ask_service.send(s, settings, other, link.token, "x")
        assert e.value.code == "ask_off"
        stats = await ask_service.stats(s)
        assert stats["links"] == 1 and stats["reported"] == 1


@pytest.mark.asyncio
async def test_new_person_through_a_link_is_a_referral(session_factory):
    from app.database.models import AskLink
    from app.services import user_service
    from tests.conftest import make_user

    async with session_factory() as s:
        owner = await make_user(s)
        link = await ask_service.link_of(s, owner)
        newbie, created = await user_service.get_or_create(s, 987654321, None, f"q_{link.token}")
        assert created and newbie.referred_by_id == owner.id
        again, created2 = await user_service.get_or_create(s, 987654321, None, f"q_{link.token}")
        assert not created2  # an existing user is never re-counted
        row = await s.scalar(select(AskLink).where(AskLink.user_id == owner.id))
        await s.refresh(row)
        assert row.joined == 1


class _Msg:
    def __init__(self, text: str = "") -> None:
        self.text = text
        self.sent: list[tuple[str, dict]] = []

    async def answer(self, text, **kw):
        self.sent.append((text, kw))


@pytest.mark.asyncio
async def test_bot_flow_start_link_write_and_get_own_link(session_factory):
    from aiogram.fsm.context import FSMContext
    from aiogram.fsm.storage.base import StorageKey
    from aiogram.fsm.storage.memory import MemoryStorage

    from app.bot.handlers import ask as ask_handlers
    from tests.conftest import make_user

    notifier = RecordingNotifier()
    async with session_factory() as s:
        owner, writer = await make_user(s), await make_user(s)
        link = await ask_service.link_of(s, owner)
        state = FSMContext(storage=MemoryStorage(), key=StorageKey(bot_id=1, chat_id=writer.telegram_id, user_id=writer.telegram_id))

        start = _Msg()
        await ask_handlers.start_ask(start, state, s, writer, link.token, "uz")
        assert await state.get_state() == ask_handlers.AskForm.text.state
        assert "anonim savol" in start.sent[0][0]

        msg = _Msg("Ertaga darsga kelasanmi?")
        await ask_handlers.on_question(msg, s, "uz", state, writer, notifier)
        assert await state.get_state() is None
        assert "Yuborildi" in msg.sent[0][0]
        markup = msg.sent[0][1]["reply_markup"]
        assert markup.inline_keyboard[0][0].callback_data == "ak:mine:0:"  # the viral step: get your own link
        assert ("user", owner.id, "notify_ask_new") in notifier.calls

        own = _Msg()
        await ask_handlers.start_ask(own, state, s, owner, link.token, "uz")  # the owner opens their own link
        assert "sizning havolangiz" in own.sent[0][0].lower() and await state.get_state() is None


def test_app_api_inbox_answer_and_report(tmp_path):
    notifier = RecordingNotifier()
    app, _ = make_web(tmp_path, notifier=notifier, bot_username="kiut_test_bot")
    with TestClient(app) as client:
        owner = register(client, 61)
        writer = register(client, 62)
        box = client.get("/api/ask", headers=H(61)).json()
        assert box["link"].startswith("https://t.me/kiut_test_bot?start=q_") and box["enabled"] and box["items"] == []

        async def send():
            from app.core.config import Settings
            from app.database.models import User

            async with app.state.deps.session_factory() as s:
                w = await s.get(User, writer["id"])
                settings = Settings(bot_token="123456:TEST-TOKEN", database_url="sqlite+aiosqlite://")
                return (await ask_service.send(s, settings, w, box["token"], "Eng yaxshi oʻqituvchi kim?"))[0].id

        import asyncio

        qid = asyncio.run(send())
        box = client.get("/api/ask", headers=H(61)).json()
        assert box["new"] == 1 and box["items"][0]["text"] == "Eng yaxshi oʻqituvchi kim?"
        assert client.post(f"/api/ask/{qid}/answer", headers=H(62), json={"text": "x"}).status_code == 404  # not theirs
        r = client.post(f"/api/ask/{qid}/answer", headers=H(61), json={"text": "Hammasi zoʻr!"})
        assert r.status_code == 200 and r.json()["item"]["status"] == "answered"
        assert ("user", writer["id"], "notify_ask_answer") in notifier.calls
        assert client.post("/api/ask/read", headers=H(61), json={}).json() == {"ok": True}
        assert client.post("/api/ask/toggle", headers=H(61), json={"on": False}).json() == {"enabled": False}
        assert client.post(f"/api/ask/{qid}/report", headers=H(61), json={}).json() == {"ok": True}
        assert client.get("/api/ask", headers=H(61)).json()["items"] == []
        assert owner["id"] != writer["id"]


def test_texts_menu_and_assets():
    from app.bot.keyboards import inline

    keys = [k for k in LOCALES["uz"] if k.startswith(("app_ask_", "ask_", "btn_ask", "notify_ask_", "app_err_ask_"))]
    assert len(keys) > 50
    for key in keys:
        uz = LOCALES["uz"][key]
        assert "'" not in uz, key
        names = set(re.findall(r"{(\w+)}", uz))
        for lang in ("ru", "en"):
            assert set(re.findall(r"{(\w+)}", LOCALES[lang][key])) == names, (lang, key)
    menu = inline.main_menu("uz", "https://example.org/app")
    assert any(b.callback_data == "ak:mine:0:" for row in menu.inline_keyboard for b in row)
    share = inline.ask_mine("uz", "", "https://t.me/bot?start=q_abc")
    assert share.inline_keyboard[0][0].url.startswith("https://t.me/share/url?url=https%3A%2F%2Ft.me%2Fbot")
    html = (ROOT / "app/webapp/static/index.html").read_text(encoding="utf-8")
    assert 'id="home-ask"' in html and "ask.js?v=" in html and (ROOT / "app/webapp/static/ask_story.jpg").stat().st_size > 20_000
    for lang in ("uz", "ru", "en"):
        assert "/ask" in LOCALES[lang]["bot_help"] and "notify_whats_new_v24.2" in LOCALES[lang]
