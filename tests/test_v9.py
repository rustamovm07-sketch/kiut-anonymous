"""v9: chat history on the server (1 day / Premium 5 days), photos as files, replies and
reactions after a restart, KIUT programmes, FAQ (app + bot) and the new texts."""

from __future__ import annotations

import json
import re
import time
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.bot.keyboards import inline
from app.core import kiut
from app.core.config import Settings
from app.database.base import utcnow
from app.database.models import AnonymousMatch, ChatMessage
from app.database.repositories import user_repo
from app.services import chat_history_service, media_service, profile_service
from tests.conftest import make_user
from tests.test_v7 import run
from tests.test_webapp import H, close, connect, make_web, pair, png_b64, register

TOKEN = "123456:TEST-TOKEN"
ROOT = Path(__file__).resolve().parents[1]
LOCALES = {lang: json.loads((ROOT / "app/localization/locales" / f"{lang}.json").read_text(encoding="utf-8"))
           for lang in ("uz", "ru", "en")}


def settle():
    """Let the hub finish its database work for the last message before the sockets close."""
    time.sleep(0.4)


def history(client, uid, match_id, after=0):
    r = client.get(f"/api/chats/{match_id}/messages?after={after}", headers=H(uid))
    assert r.status_code == 200, r.text
    return r.json()


def recv(sock, kind, limit=12):
    for _ in range(limit):
        msg = sock.receive_json()
        if msg.get("type") == kind:
            return msg
    raise AssertionError(kind)


# ------------------------------------------------------------ chat history

def test_messages_are_kept_for_both_sides(web_hist):
    client, hub = web_hist
    ca, a, cb, b, match_id = pair(client)
    a.send_json({"type": "message", "kind": "text", "text": "salom", "client_id": "c1"})
    first = recv(b, "message")
    recv(a, "ack")
    b.send_json({"type": "message", "kind": "text", "text": "va alaykum", "client_id": "c2",
                 "reply": {"id": first["id"], "text": "salom"}})
    second = recv(a, "message")
    recv(b, "ack")
    a.send_json({"type": "message", "kind": "image", "image": png_b64(), "client_id": "c3"})
    photo = recv(b, "message")
    recv(a, "ack")

    mine = history(client, 1, match_id)
    assert mine["hours"] == 24
    assert [(m["dir"], m["kind"]) for m in mine["items"]] == [("out", "text"), ("in", "text"), ("out", "image")]
    assert mine["items"][1]["reply"] == {"id": first["id"], "text": "salom", "mine": True}
    assert mine["items"][2]["image"] == photo["image"]
    theirs = history(client, 2, match_id)
    assert [m["dir"] for m in theirs["items"]] == ["in", "out", "in"]
    assert theirs["items"][1]["reply"]["mine"] is False
    # only newer than a known id
    assert [m["id"] for m in history(client, 1, match_id, after=second["id"])["items"]] == [photo["id"]]
    # a stranger cannot read it
    register(client, 3)
    assert client.get(f"/api/chats/{match_id}/messages", headers=H(3)).status_code == 404
    settle()
    close(ca, cb)


def test_edit_unsend_react_reach_the_history_and_survive_a_restart(web_hist):
    client, hub = web_hist
    ca, a, cb, b, match_id = pair(client)
    a.send_json({"type": "message", "kind": "text", "text": "birinchi", "client_id": "c1"})
    m1 = recv(b, "message")
    recv(a, "ack")
    a.send_json({"type": "message", "kind": "image", "image": png_b64(), "client_id": "c2"})
    m2 = recv(b, "message")
    recv(a, "ack")
    name = m2["image"].rsplit("/", 1)[1]
    assert media_service.media_file(hub._settings, "chat", name) is not None

    hub._msgs.clear()  # as after a server restart: only the stored history knows the messages
    b.send_json({"type": "react", "id": m1["id"], "emoji": "🔥"})
    assert recv(a, "react")["emoji"] == "🔥"
    a.send_json({"type": "edit", "id": m1["id"], "text": "tuzatildi"})
    assert recv(b, "edit")["text"] == "tuzatildi"
    a.send_json({"type": "unsend", "id": m2["id"]})
    assert recv(b, "unsend")["id"] == m2["id"]
    b.send_json({"type": "message", "kind": "text", "text": "javob", "client_id": "c3", "reply": {"id": m1["id"], "text": "x"}})
    assert recv(a, "message")["reply"]["mine"] is True

    items = history(client, 1, match_id)["items"]
    assert items[0]["text"] == "tuzatildi" and items[0]["edited"] and items[0]["reactions"] == {"partner": "🔥"}
    assert history(client, 2, match_id)["items"][0]["reactions"] == {"you": "🔥"}
    assert m2["id"] not in [m["id"] for m in items]
    assert media_service.media_file(hub._settings, "chat", name) is None  # the photo file went too
    settle()
    close(ca, cb)


def test_view_once_photos_are_never_stored(web_hist):
    client, hub = web_hist
    ca, a, cb, b, match_id = pair(client)

    async def premium(session):
        user = await user_repo.get_by_telegram_id(session, 1)
        user.is_premium = True
        user.premium_until = utcnow() + timedelta(days=5)
        await session.commit()
        return user.id

    hub._prefs.pop(run(hub, premium), None)
    a.send_json({"type": "message", "kind": "image", "image": png_b64(), "once": True, "client_id": "o1"})
    got = recv(b, "message")
    assert got["once"] and got["image"].startswith("data:image/")
    recv(a, "ack")
    assert history(client, 2, match_id)["items"] == []
    settle()
    close(ca, cb)


def test_ready_snapshot_has_the_last_message(web_hist):
    client, hub = web_hist
    ca, a, cb, b, match_id = pair(client)
    b.send_json({"type": "message", "kind": "text", "text": "kechqurun gaplashamiz", "client_id": "c1"})
    recv(a, "message")
    recv(b, "ack")
    close(ca)
    ca, a, ready = connect(client, 1)
    entry = next(c for c in ready["chats"] if c["match_id"] == match_id)
    assert entry["last"]["text"] == "kechqurun gaplashamiz" and entry["last"]["mine"] is False
    settle()
    close(ca, cb)


async def _chat(session, a, b, status="active"):
    match = AnonymousMatch(user_a_id=a.id, user_b_id=b.id, status=status)
    session.add(match)
    await session.commit()
    return match


async def test_history_window_and_cleanup(session, tmp_path):
    settings = Settings(bot_token=TOKEN, media_dir=str(tmp_path / "media"))
    free_a, free_b = await make_user(session), await make_user(session)
    rich, other = await make_user(session, is_premium=True, premium_until=utcnow() + timedelta(days=30)), await make_user(session)
    ended_a, ended_b = await make_user(session), await make_user(session)
    free_chat = await _chat(session, free_a, free_b)
    rich_chat = await _chat(session, rich, other)
    ended_chat = await _chat(session, ended_a, ended_b, status="ended")
    now = utcnow()
    photo = chat_history_service.save_image(settings, png_b64())
    rows = [  # (id, chat, sender, hours ago, media)
        (1, free_chat, free_a, 2, None), (2, free_chat, free_a, 30, photo),
        (3, rich_chat, rich, 30, None), (4, rich_chat, other, 100, None), (5, rich_chat, rich, 130, None),
        (6, ended_chat, ended_a, 1, None),
    ]
    for mid, chat, sender, ago, media in rows:
        await chat_history_service.store(session, message_id=mid, match_id=chat.id, sender_id=sender.id, kind="image" if media else "text",
                                         text=f"m{mid}", media=media, at=now - timedelta(hours=ago))
    # the reader's window: free 24 h, Premium 120 h (the partner of a Premium user stays on 24 h)
    assert [m["id"] for m in await chat_history_service.history(session, settings, free_a, free_chat.id)] == [1]
    assert [m["id"] for m in await chat_history_service.history(session, settings, rich, rich_chat.id)] == [3, 4]
    assert [m["id"] for m in await chat_history_service.history(session, settings, other, rich_chat.id)] == []

    removed = await chat_history_service.cleanup(session, settings)
    assert removed == 3  # #2 (free chat, > 24 h), #5 (> 120 h), #6 (ended chat)
    left = sorted((await session.execute(select(ChatMessage.id))).scalars())
    assert left == [1, 3, 4]
    assert media_service.media_file(settings, "chat", photo) is None


def test_media_paths_are_strict(tmp_path):
    settings = Settings(bot_token=TOKEN, media_dir=str(tmp_path / "m"))
    name = media_service.save_file(settings, "chat", b"ID3....", ".mp3")
    assert media_service.media_file(settings, "chat", name) is not None
    assert media_service.media_type(name) == "audio/mpeg"
    assert media_service.media_file(settings, "photos", name) is None  # only JPEG outside chat/
    assert media_service.media_file(settings, "chat", "../x.jpg") is None
    assert media_service.media_file(settings, "chat", "a.exe") is None


# ------------------------------------------------------------ KIUT programmes

def test_programme_list():
    assert len(kiut.PROGRAMS) == 47 and len(set(kiut.PROGRAM_CODES)) == 47
    assert {"ise", "bma", "ban", "ier", "uzb"} <= set(kiut.PROGRAM_CODES)
    assert {p[1] for p in kiut.PROGRAMS} == {g[0] for g in kiut.FACULTY_GROUPS}
    assert sum(len(g["items"]) for g in kiut.groups_payload()) == 47
    assert kiut.is_valid_faculty("ise") and kiut.is_valid_faculty("other") and kiut.is_valid_faculty("it")  # legacy
    assert not kiut.is_valid_faculty("ISE") and not kiut.is_valid_faculty("xyz") and not kiut.is_valid_faculty(None)
    assert kiut.group_of("ban") == "economics"


async def test_profile_takes_a_programme(session):
    user = await make_user(session)
    profile = await profile_service.update_profile(session, user, {"faculty": "ise", "course": 2})
    assert profile.faculty == "ise"
    from app.services.errors import ServiceError

    with pytest.raises(ServiceError):
        await profile_service.update_profile(session, user, {"faculty": "harvard"})


def test_profile_options_and_texts(web_hist):
    client, _ = web_hist
    register(client, 1)
    opts = client.get("/api/me/profile", headers=H(1)).json()["options"]
    assert opts["faculties"][-1] == "other" and len(opts["faculties"]) == 48
    assert [g["key"] for g in opts["faculty_groups"]][:2] == ["digital", "economics"]
    for lang, data in LOCALES.items():
        for code in kiut.PROGRAM_CODES:
            assert data[f"fac_{code}"] == code.upper() and data[f"fac_name_{code}"], (lang, code)
        for key, *_ in kiut.FACULTY_GROUPS:
            assert data[f"fac_group_{key}"]


# ------------------------------------------------------------ FAQ

def test_faq_texts_match_the_app():
    src = (ROOT / "app/webapp/static/v9.js").read_text(encoding="utf-8")
    numbers = sorted(int(n) for block in re.findall(r"\[\s*'\w+',\s*\[([\d,\s]+)\]\s*\]", src) for n in block.split(","))
    assert numbers == list(range(1, 25))
    cats = set(re.findall(r"\[\s*'(\w+)',\s*\[[\d,\s]+\]\s*\]", src))
    for lang, data in LOCALES.items():
        for n in numbers:
            assert data[f"app_faq_q_{n}"] and data[f"app_faq_a_{n}"], (lang, n)
        for cat in cats:
            assert data[f"app_faq_cat_{cat}"]


def test_bot_faq_message_and_menu():
    from app.bot.handlers import menu

    for lang in ("uz", "ru", "en"):
        text = menu.faq_text(lang)
        assert len(text) < 4096 and text.count("<blockquote expandable>") == len(menu.BOT_FAQ)
        assert "{" not in text  # every placeholder filled
    kb = inline.help_menu("uz", "https://example.org/app").inline_keyboard  # v22: FAQ lives under Help
    assert any(b.callback_data == "m:faq" for row in kb for b in row)
    faq = inline.faq_menu("en", "https://example.org/app").inline_keyboard
    assert faq[0][0].web_app.url == "https://example.org/app?go=faq"


def test_whats_new_v9_and_privacy():
    from app.core import release

    assert any(c["version"] == "9.0" for c in release.CHANGELOG)  # v10 is newer; the v9 notes stay
    for lang, data in LOCALES.items():
        assert "{history_free}" in data["notify_whats_new_v9"]
        assert "5" in data["privacy"] and "app_history_note" in data
        assert data["cmd_faq"] and data["btn_faq"]


def test_app_strings_used_by_v9_exist():
    used = set()
    for name in ("app.js", "v9.js", "support.js", "v6.js"):
        src = (ROOT / "app/webapp/static" / name).read_text(encoding="utf-8")
        used |= {k for k in re.findall(r"S\('((?:app_faq|app_msg|app_faculty|app_history|app_photos|fac_group|fac_other)[a-z0-9_]*)'", src)
                 if not k.endswith("_")}  # 'app_faq_q_' + n: prefixes, checked in test_faq_texts_match_the_app
    assert len(used) > 12
    for lang, data in LOCALES.items():
        assert not [k for k in used if k not in data], lang


# ------------------------------------------------------------ replies to comments

def test_replies_to_comments(tmp_path):
    from tests.test_v7 import Recorder

    notifier = Recorder()
    app, hub = make_web(tmp_path, notifier, post_premoderation=False)
    with TestClient(app) as client:
        for uid in (1, 2, 3):
            register(client, uid)
        post = client.post("/api/posts", headers=H(1), json={"kind": "question", "text": "Kutubxona soat nechagacha ishlaydi?"}).json()["post"]
        other = client.post("/api/posts", headers=H(1), json={"kind": "confession", "text": "Boshqa bir post matni shu"}).json()["post"]
        first = client.post(f"/api/posts/{post['id']}/comments", headers=H(2), json={"text": "18:00 gacha"}).json()["comment"]
        assert first["reply_to"] is None
        notifier.calls.clear()
        r = client.post(f"/api/posts/{post['id']}/comments", headers=H(3), json={"text": "Shanbada ham?", "reply_to": first["id"]})
        assert r.status_code == 200 and r.json()["comment"]["reply_to"] == first["id"]
        sent = [c[2] for c in notifier.calls if c[0] == "user"]
        assert "notify_answer" in sent and "notify_comment_reply" in sent  # post author + the answered person
        # the post author answering a comment: only the comment's author is told
        notifier.calls.clear()
        client.post(f"/api/posts/{post['id']}/comments", headers=H(1), json={"text": "Ha, shanbada ham", "reply_to": first["id"]})
        assert [c[2] for c in notifier.calls if c[0] == "user"] == ["notify_comment_reply"]
        # a comment of another post, or a deleted one, cannot be answered
        bad = client.post(f"/api/posts/{other['id']}/comments", headers=H(3), json={"text": "javob", "reply_to": first["id"]})
        assert bad.status_code == 404 and bad.json()["detail"] == "reply_gone"
        assert client.delete(f"/api/comments/{first['id']}", headers=H(2)).status_code == 200
        gone = client.post(f"/api/posts/{post['id']}/comments", headers=H(3), json={"text": "yana", "reply_to": first["id"]})
        assert gone.status_code == 404
        detail = client.get(f"/api/posts/{post['id']}", headers=H(3)).json()
        assert [c["reply_to"] for c in detail["comments"]] == [first["id"], first["id"]]
        settle()


def test_reply_texts_exist():
    for lang, data in LOCALES.items():
        for key in ("app_reply", "app_answer_btn", "app_reply_to", "app_reply_ph", "app_reply_gone", "app_reply_deleted",
                    "notify_comment_reply"):
            assert data[key], (lang, key)
        assert "{name}" in data["app_reply_to"]


# ------------------------------------------------------------ fixtures

@pytest.fixture
def web_hist(tmp_path):
    app, hub = make_web(tmp_path)
    with TestClient(app) as client:
        yield client, hub
