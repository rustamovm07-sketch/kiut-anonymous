"""v8 growth: chat streaks, invite milestones, inline polls, the bot in groups,
the auto-posting channel and the admin "Growth" section."""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from aiogram.types import CallbackQuery, Chat, Message
from aiogram.types import User as TgUser
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.bot.keyboards import inline
from app.bot.middlewares.user import _is_public_event
from app.core.config import Settings
from app.core.text import tashkent_date
from app.database.base import utcnow
from app.database.models import (
    KIND_COMMUNITY,
    KIND_CONFESSION,
    REFERRAL_PENDING,
    STATUS_APPROVED,
    STATUS_PENDING,
    ChannelPost,
    ChatStreak,
    InlinePoll,
    Post,
    Referral,
    ReferralReward,
)
from app.localization import t
from app.services import channel_service, group_service, inline_poll_service, rewards_service, streak_service
from app.services.errors import ServiceError
from tests.conftest import make_user
from tests.test_v7 import Recorder, recv_until, run
from tests.test_webapp import H, close, connect, make_web, pair, register

TOKEN = "123456:TEST-TOKEN"
ROOT = Path(__file__).resolve().parents[1]
LOCALES = {lang: json.loads((ROOT / "app/localization/locales" / f"{lang}.json").read_text(encoding="utf-8"))
           for lang in ("uz", "ru", "en")}


def noon(day: int) -> datetime:
    """12:00 Tashkent on 2026-12-<day>."""
    return datetime(2026, 12, day, 7, 0, tzinfo=timezone.utc)


# ------------------------------------------------------------ streaks

async def test_streak_needs_both_and_grows_day_by_day(session):
    a = await make_user(session)
    b = await make_user(session)
    assert (await streak_service.record_message(session, a.id, b.id, noon(1))).grew is False
    # the same person again that day: nothing to write
    assert await streak_service.record_message(session, a.id, b.id, noon(1)) is None
    change = await streak_service.record_message(session, b.id, a.id, noon(1))
    assert change.grew and change.view == {"n": 1, "best": 1, "today": True, "risk": False} and change.reward == 0
    assert await streak_service.record_message(session, b.id, a.id, noon(1)) is None

    await streak_service.record_message(session, b.id, a.id, noon(2))
    change = await streak_service.record_message(session, a.id, b.id, noon(2))
    assert change.grew and change.view["n"] == 2

    # next day nobody has written yet: the streak is still there, but at risk
    assert await streak_service.view_for_pair(session, a.id, b.id, noon(3)) == {"n": 2, "best": 2, "today": False, "risk": True}
    # a missed day: gone, and it starts again from 1 (the best stays)
    assert (await streak_service.view_for_pair(session, a.id, b.id, noon(4)))["n"] == 0
    await streak_service.record_message(session, a.id, b.id, noon(4))
    change = await streak_service.record_message(session, b.id, a.id, noon(4))
    assert change.view == {"n": 1, "best": 2, "today": True, "risk": False}
    views = await streak_service.views_for(session, b.id, [a.id, 999999], noon(4))
    assert views == {a.id: change.view}


async def test_streak_reward_points_for_both(session):
    a = await make_user(session, points=0)
    b = await make_user(session, points=5)
    low, high = streak_service.pair_key(a.id, b.id)
    session.add(ChatStreak(user_low_id=low, user_high_id=high, streak=6, best=6,
                           last_day=tashkent_date(noon(9)), low_wrote=False, high_wrote=False))
    await session.commit()
    await streak_service.record_message(session, a.id, b.id, noon(10))
    change = await streak_service.record_message(session, b.id, a.id, noon(10))
    assert change.view["n"] == 7 and change.reward == streak_service.STREAK_REWARDS[7]
    await session.refresh(a)
    await session.refresh(b)
    assert a.points == 20 and b.points == 25
    assert streak_service.celebrate(7) and not streak_service.celebrate(8)
    assert await streak_service.record_message(session, a.id, a.id, noon(10)) is None


async def test_streak_evening_reminders_once_a_day(session):
    a = await make_user(session)
    b = await make_user(session)
    c = await make_user(session)
    d = await make_user(session)
    yesterday = tashkent_date(noon(14))
    for x, y, n in ((a, b, 3), (c, d, 1)):  # a 1-day streak is not worth a reminder
        low, high = streak_service.pair_key(x.id, y.id)
        session.add(ChatStreak(user_low_id=low, user_high_id=high, streak=n, best=n, last_day=yesterday,
                               low_wrote=False, high_wrote=False))
    await session.commit()
    await streak_service.record_message(session, a.id, b.id, noon(15))  # a already wrote today
    due = await streak_service.due_reminders(session, noon(15) + timedelta(hours=8))
    assert due == [(b.id, a.id, 3)]
    assert await streak_service.due_reminders(session, noon(15) + timedelta(hours=9)) == []


def test_streak_event_reaches_both_in_the_chat(tmp_path):
    app, hub = make_web(tmp_path, chat_streaks=True)
    with TestClient(app) as client:
        ca, a, cb, b, match_id = pair(client)
        a.send_json({"type": "message", "kind": "text", "text": "salom", "client_id": "c1"})
        assert b.receive_json()["type"] == "message"
        assert a.receive_json()["type"] == "ack"
        b.send_json({"type": "message", "kind": "text", "text": "salom!", "client_id": "c2"})
        ev_a = recv_until(a, "streak")
        ev_b = recv_until(b, "streak")
        for ev in (ev_a, ev_b):
            assert ev["match_id"] == match_id and ev["n"] == 1 and ev["grew"] and ev["today"] and not ev["risk"]
        # the chat list (sent on connect) knows the streak too
        close(ca)
        ca, a, ready = connect(client, 1)
        entry = next(c for c in ready["chats"] if c["match_id"] == match_id)
        assert entry["streak"] == {"n": 1, "best": 1, "today": True, "risk": False}
        close(ca, cb)


# ------------------------------------------------------------ invite milestones

async def _invite(session, referrer, created):
    friend = await make_user(session, referred_by_id=referrer.id)
    session.add(Referral(referrer_id=referrer.id, referred_id=friend.id, status=REFERRAL_PENDING, created_at=created))
    await session.commit()
    return friend


async def test_invite_milestones_give_premium_once(session):
    settings = Settings(bot_token=TOKEN, referral_milestones="1:1,3:3", referral_daily_cap=10)
    assert settings.referral_milestone_list == [(1, 1), (3, 3)]
    referrer = await make_user(session)
    now = utcnow()
    friends = [await _invite(session, referrer, now - timedelta(days=2)) for _ in range(3)]

    first = await rewards_service.qualify_referral(session, settings, friends[0], now)
    assert first.milestones == [(1, 1)]
    await session.refresh(referrer)
    assert referrer.has_premium()
    second = await rewards_service.qualify_referral(session, settings, friends[1], now)
    assert second.milestones == []
    third = await rewards_service.qualify_referral(session, settings, friends[2], now)
    assert third.milestones == [(3, 3)]
    assert await rewards_service.grant_milestones(session, settings, referrer) == []
    rows = (await session.execute(select(ReferralReward).where(ReferralReward.user_id == referrer.id))).scalars().all()
    assert sorted(r.level for r in rows) == [1, 3]

    stats = await rewards_service.referral_stats(session, referrer, settings)
    assert stats["qualified"] == 3 and all(m["done"] for m in stats["milestones"]) and stats["next"] is None


async def test_referral_counts_the_same_day(session):
    """v8: no "come back on another day" step - accepting the rules is enough."""
    settings = Settings(bot_token=TOKEN, referral_milestones="1:1")
    referrer = await make_user(session, points=0)
    friend = await _invite(session, referrer, utcnow())
    result = await rewards_service.qualify_referral(session, settings, friend)
    assert result is not None and result.points == settings.referral_bonus_points and result.milestones == [(1, 1)]
    assert await rewards_service.qualify_referral(session, settings, friend) is None  # pays once


def test_friend_accepting_the_rules_rewards_the_inviter(tmp_path):
    notifier = Recorder()
    app, hub = make_web(tmp_path, notifier)
    with TestClient(app) as client:
        register(client, 1)

        async def code(session):
            from app.database.repositories import user_repo

            return (await user_repo.get_by_telegram_id(session, 1)).referral_code

        ref = run(hub, code)
        # the friend opens the Mini App from the invite link (Telegram passes start_param)
        import time

        from app.webapp.auth import sign_init_data

        raw = sign_init_data({"auth_date": str(int(time.time())), "start_param": f"ref_{ref}",
                              "user": json.dumps({"id": 2, "first_name": "Do'st"})}, TOKEN)
        friend = {"Authorization": "tma " + raw}
        assert client.post("/api/bootstrap", headers=friend, json={}).status_code == 200
        assert not [c for c in notifier.calls if c[0] == "user" and c[2] == "notify_referral"]
        assert client.post("/api/accept-terms", headers=friend, json={}).status_code == 200
        sent = [c for c in notifier.calls if c[0] == "user" and c[2] == "notify_referral"]
        assert len(sent) == 1
        gifts = [c for c in notifier.calls if c[0] == "user" and c[2] == "notify_referral_milestone"]
        assert len(gifts) == 1
        rewards = client.get("/api/me/rewards", headers=H(1)).json()
        assert rewards["referral"]["qualified"] == 1 and rewards["premium"]


def test_posts_are_published_at_once(tmp_path):
    notifier = Recorder()
    app, hub = make_web(tmp_path, notifier, post_premoderation=False)
    with TestClient(app) as client:
        register(client, 1)
        assert client.post("/api/bootstrap", headers=H(1), json={}).json()["config"]["premoderation"] is False
        r = client.post("/api/posts", headers=H(1), json={"kind": "confession", "text": "Bugun birinchi marta kutubxonaga bordim"})
        assert r.status_code == 200 and r.json()["published"] is True
        assert not [c for c in notifier.calls if c[0] == "new_post"]  # nobody is asked to approve
        register(client, 2)
        feed = client.get("/api/feed?kind=confession", headers=H(2)).json()["items"]
        assert [p["text"] for p in feed] == ["Bugun birinchi marta kutubxonaga bordim"]
        poll = client.post("/api/polls", headers=H(1), json={"question": "Ertaga dars bormi?", "options": ["Ha", "Yoʻq"], "days": 1})
        assert poll.status_code == 200 and poll.json()["published"] is True


def test_premoderation_can_be_switched_back_on(tmp_path):
    notifier = Recorder()
    app, hub = make_web(tmp_path, notifier, post_premoderation=True)
    with TestClient(app) as client:
        register(client, 1)
        r = client.post("/api/posts", headers=H(1), json={"kind": "confession", "text": "Moderatsiyadan oʻtadigan post"})
        assert r.json()["published"] is False and [c for c in notifier.calls if c[0] == "new_post"]


def test_milestone_setting_is_validated():
    assert Settings(bot_token=TOKEN, referral_milestones="10:30, 1:1").referral_milestone_list == [(1, 1), (10, 30)]
    with pytest.raises(Exception):
        Settings(bot_token=TOKEN, referral_milestones="abc")


def test_rewards_api_lists_milestones(tmp_path):
    app, hub = make_web(tmp_path)
    with TestClient(app) as client:
        register(client, 1)
        r = client.get("/api/me/rewards", headers=H(1))
        assert r.status_code == 200
        ref = r.json()["referral"]
        assert ref["inline"] is True and ref["link"].endswith("?start=ref_" + ref["link"].rsplit("ref_", 1)[1])
        assert [m["friends"] for m in ref["milestones"]] == [1, 3, 5, 10]
        assert ref["next"] == {"friends": 1, "days": 1, "done": False}


# ------------------------------------------------------------ inline polls

def test_poll_text_parsing():
    assert inline_poll_service.parse("Ertaga dars bormi? | Ha | Yoʻq") == ("Ertaga dars bormi?", ["Ha", "Yoʻq"])
    assert inline_poll_service.parse("Qaysi? ; A ; a ; B") == ("Qaysi?", ["A", "B"])  # duplicates dropped
    assert inline_poll_service.parse("Faqat savol?") is None
    assert inline_poll_service.parse("Savol? | bitta") is None
    many = inline_poll_service.parse("Q?? | " + " | ".join(str(i) for i in range(10)))
    assert len(many[1]) == inline_poll_service.MAX_OPTIONS
    assert inline_poll_service.question_only("  ab ") is None and inline_poll_service.question_only("Bugun?") == "Bugun?"
    assert inline_poll_service.default_options("en") == ["Yes", "No", "Not sure"]


async def test_poll_votes_change_and_render(session):
    poll = await inline_poll_service.draft(session, 77, "uz", "Kim <yaxshi>?", ["A", "B"])
    again = await inline_poll_service.draft(session, 77, "uz", "Kim <yaxshi>?", ["A", "B"])
    assert again.id == poll.id and len(poll.token) == 12
    assert await inline_poll_service.vote(session, poll, 1, 0) == "new"
    assert await inline_poll_service.vote(session, poll, 1, 0) == "same"
    assert await inline_poll_service.vote(session, poll, 2, 0) == "new"
    assert await inline_poll_service.vote(session, poll, 1, 1) == "changed"
    assert await inline_poll_service.vote(session, poll, 3, 5) is None
    assert inline_poll_service.counts_of(poll) == [1, 1] and poll.total == 2
    text = inline_poll_service.render(poll)
    assert "Kim &lt;yaxshi&gt;?" in text and "50%" in text and t("uz", "poll_footer", n=2) in text
    assert await inline_poll_service.stats(session) == {"polls": 1, "votes": 2}


async def test_poll_drafts_are_cleaned_up(session):
    draft = await inline_poll_service.draft(session, 5, "en", "Unused?", ["x", "y"])
    used = await inline_poll_service.draft(session, 5, "en", "Used?", ["x", "y"])
    await inline_poll_service.vote(session, used, 9, 1)
    old = utcnow() - timedelta(days=2)
    draft.created_at = old
    used.created_at = old
    await session.commit()
    assert await inline_poll_service.cleanup(session) == 1
    left = (await session.execute(select(InlinePoll.question))).scalars().all()
    assert left == ["Used?"]


# ------------------------------------------------------------ groups

async def test_group_lifecycle_and_anonymous_messages(session):
    settings = Settings(bot_token=TOKEN, group_anon_daily_limit=2)
    group, newly = await group_service.ensure(session, -1001, "IT-21", "uz", 55)
    assert newly and group.active and group.anon_enabled and len(group.token) == 12
    assert (await group_service.ensure(session, -1001, "IT-21 guruh"))[1] is False
    assert (await group_service.by_token(session, group.token)).title == "IT-21 guruh"
    assert await group_service.by_token(session, "x" * 40) is None

    user = await make_user(session)
    for bad, code in (("hi", "too_short"), ("join t.me/spam now", "links_blocked")):
        with pytest.raises(ServiceError) as err:
            await group_service.create_anon(session, settings, user, group, bad)
        assert err.value.code == code
    m1 = await group_service.create_anon(session, settings, user, group, "  Ertaga imtihon bormi?  ")
    assert m1.text == "Ertaga imtihon bormi?" and m1.author_id == user.id
    await group_service.create_anon(session, settings, user, group, "Yana bir savol")
    with pytest.raises(ServiceError) as err:
        await group_service.create_anon(session, settings, user, group, "Uchinchi xabar")
    assert err.value.code == "daily_limit"
    assert group.anon_count == 2

    await group_service.set_option(session, group, anon=False, language="ru")
    assert group.language == "ru"
    other = await make_user(session)
    with pytest.raises(ServiceError) as err:
        await group_service.create_anon(session, settings, other, group, "Salom guruh")
    assert err.value.code == "anon_off"

    await group_service.deactivate(session, -1001)
    with pytest.raises(ServiceError) as err:
        await group_service.create_anon(session, settings, other, group, "Salom guruh")
    assert err.value.code == "group_gone"
    assert (await group_service.ensure(session, -1001, "IT-21"))[1] is True  # added back

    await group_service.migrate(session, -1001, -1002)
    assert await group_service.by_chat(session, -1002) is not None
    overview = await group_service.overview(session)
    assert overview["active"] == 1 and overview["messages"] == 2


async def test_group_reports_hide_after_three_people(session):
    settings = Settings(bot_token=TOKEN)
    group, _ = await group_service.ensure(session, -2001, "Kurs", "uz")
    user = await make_user(session)
    msg = await group_service.create_anon(session, settings, user, group, "Bir anonim xabar")
    assert (await group_service.report(session, msg.id, 11))[1] == "created"
    assert (await group_service.report(session, msg.id, 11))[1] == "duplicate"
    assert (await group_service.report(session, msg.id, 12))[1] == "created"
    hidden, status = await group_service.report(session, msg.id, 13)
    assert status == "hidden" and hidden.hidden and hidden.reports == 3
    assert (await group_service.report(session, msg.id, 14))[1] == "gone"
    assert (await group_service.report(session, 999999, 14))[1] == "gone"


def test_public_events_pass_the_middleware():
    now = datetime.now(timezone.utc)
    person = TgUser(id=5, is_bot=False, first_name="A")
    in_group = Message(message_id=1, date=now, chat=Chat(id=-100, type="supergroup"), from_user=person, text="/top")
    in_private = Message(message_id=1, date=now, chat=Chat(id=5, type="private"), from_user=person, text="hi")
    in_channel = Message(message_id=1, date=now, chat=Chat(id=-200, type="channel"), text="x")
    assert _is_public_event(in_group) and not _is_public_event(in_private) and not _is_public_event(in_channel)

    def cb(data):
        return CallbackQuery(id="1", from_user=person, chat_instance="c", data=data)

    assert _is_public_event(cb("ip:abcdefabcdef:1")) and _is_public_event(cb("ga:r:5")) and _is_public_event(cb("gs:close"))
    assert not _is_public_event(cb("ga:accept:tok")) and not _is_public_event(cb("m:menu"))


def test_group_and_poll_keyboards():
    poll_kb = inline.poll_keyboard("uz", "abcdefabcdef", ["A", "B"], [0, 3], inline.bot_link("kiut_bot", "inline"))
    rows = poll_kb.inline_keyboard
    assert rows[0][0].text == "A" and rows[1][0].text == "B · 3" and rows[1][0].callback_data == "ip:abcdefabcdef:1"
    assert rows[-1][0].url == "https://t.me/kiut_bot?start=inline"
    welcome = inline.group_welcome("ru", "@kiut_bot", "TOKEN123", anon=True).inline_keyboard
    assert welcome[0][0].url == "https://t.me/kiut_bot?start=ga_TOKEN123"
    assert len(inline.group_welcome("ru", "kiut_bot", "T", anon=False).inline_keyboard) == 1
    post = inline.group_anon_post("en", "kiut_bot", "TOK", 42).inline_keyboard[0]
    assert post[1].callback_data == "ga:r:42"
    settings_kb = inline.group_settings("uz", True, "ru").inline_keyboard
    assert settings_kb[0][0].callback_data == "gs:anon_off" and settings_kb[1][1].text.startswith("✅")
    assert inline.anon_accept("uz", "TOK").inline_keyboard[0][0].callback_data == "ga:accept:TOK"
    for kb in (poll_kb, inline.group_settings("en", False, "uz")):
        for row in kb.inline_keyboard:
            for button in row:
                assert button.callback_data is None or len(button.callback_data.encode()) <= 64


# ------------------------------------------------------------ channel

class FakeBot:
    def __init__(self, fail: bool = False):
        self.fail = fail
        self.sent: list[tuple] = []

    async def send_message(self, chat_id, text, **kwargs):
        if self.fail:
            raise RuntimeError("Forbidden: bot is not a member")
        self.sent.append((chat_id, text, kwargs))
        return type("Sent", (), {"message_id": 700 + len(self.sent)})()


async def _post(session, author, **kw):
    now = utcnow()
    values = dict(author_id=author.id, kind=KIND_CONFESSION, text="Men kutubxonada uxlab qoldim", status=STATUS_APPROVED,
                  likes_count=5, comments_count=0, created_at=now, published_at=now)
    values.update(kw)
    post = Post(**values)
    session.add(post)
    await session.commit()
    return post


async def test_channel_picks_the_best_and_posts_once(session):
    settings = Settings(bot_token=TOKEN, channel_id="@kiut_test", channel_min_score=3, bot_username="kiut_bot")
    author = await make_user(session)
    best = await _post(session, author, likes_count=4, comments_count=3)  # score 10
    good = await _post(session, author, kind=KIND_COMMUNITY, section="exams", text="Imtihon <b>qiyin</b>")  # 5
    await _post(session, author, kind=KIND_COMMUNITY, section="teachers", likes_count=50)  # never reposted
    await _post(session, author, likes_count=1)  # too low
    await _post(session, author, status=STATUS_PENDING, likes_count=40)
    await _post(session, author, likes_count=40, published_at=utcnow() - timedelta(days=4))  # too old
    assert [p.id for p in await channel_service.candidates(session, settings)] == [best.id, good.id]

    bot = FakeBot()
    row = await channel_service.publish(session, bot, settings, best, by_staff=900)
    assert row.message_id == 701 and bot.sent[0][0] == "@kiut_test"
    assert "Men kutubxonada" in bot.sent[0][1] and t("uz", "channel_tag_confession") in bot.sent[0][1]
    assert str(author.id) not in bot.sent[0][1] and bot.sent[0][2]["link_preview_options"].is_disabled
    markup = bot.sent[0][2]["reply_markup"]
    assert markup.inline_keyboard[0][0].url == "https://t.me/kiut_bot?start=ch"
    with pytest.raises(ServiceError) as err:
        await channel_service.publish(session, bot, settings, best)
    assert err.value.code == "channel_done"

    text = channel_service.render(good, "uz")
    assert "&lt;b&gt;qiyin" in text and t("uz", "sec_exams") in text

    await channel_service.skip(session, good.id, by_staff=900)
    assert await channel_service.candidates(session, settings) == []
    overview = await channel_service.overview(session, settings)
    assert overview["enabled"] and overview["posted"] == 1 and overview["last_posted"]
    assert sorted(r["status"] for r in overview["recent"]) == ["posted", "skipped"]
    with pytest.raises(ServiceError):
        await channel_service.skip(session, 999999)


async def test_channel_failures_and_switch(session):
    author = await make_user(session)
    post = await _post(session, author)
    off = Settings(bot_token=TOKEN)
    assert not channel_service.enabled(off)
    with pytest.raises(ServiceError) as err:
        await channel_service.publish(session, FakeBot(), off, post)
    assert err.value.code == "channel_off"
    on = Settings(bot_token=TOKEN, channel_id="-1001234")
    assert channel_service.chat_ref(on) == -1001234
    assert channel_service.chat_ref(Settings(bot_token=TOKEN, channel_id="kiutchan")) == "@kiutchan"
    with pytest.raises(ServiceError) as err:
        await channel_service.publish(session, FakeBot(fail=True), on, post)
    assert err.value.code == "channel_failed"
    assert (await session.execute(select(ChannelPost))).first() is None  # may be tried again later


async def test_channel_schedule(session):
    settings = Settings(bot_token=TOKEN, channel_id="@c", channel_post_interval_hours=4,
                        channel_start_hour=9, channel_end_hour=22, channel_min_score=1)
    early = datetime(2026, 12, 7, 3, 0, tzinfo=timezone.utc)  # 08:00 Tashkent
    day = datetime(2026, 12, 7, 5, 0, tzinfo=timezone.utc)  # 10:00 Tashkent
    assert not channel_service.in_hours(settings, early) and channel_service.in_hours(settings, day)
    assert channel_service.due(settings, day, None)
    assert not channel_service.due(settings, day, day - timedelta(hours=1))
    assert channel_service.due(settings, day, day - timedelta(hours=5))
    assert not channel_service.due(Settings(bot_token=TOKEN), day, None)

    author = await make_user(session)
    await _post(session, author, published_at=utcnow(), likes_count=3)
    bot = FakeBot()
    now = utcnow()
    hour = now.astimezone(channel_service.TASHKENT_TZ).hour
    always = Settings(bot_token=TOKEN, channel_id="@c", channel_min_score=1, channel_start_hour=hour, channel_end_hour=hour)
    assert await channel_service.autopost(session, bot, always, now) is not None
    assert await channel_service.autopost(session, bot, always, now) is None  # not again so soon
    assert len(bot.sent) == 1


# ------------------------------------------------------------ admin "Growth"

def test_admin_growth_api(tmp_path):
    notifier = Recorder()
    notifier.bot = FakeBot()
    app, hub = make_web(tmp_path, notifier, admin_ids="900", channel_id="@kiut_test", channel_min_score=1)
    with TestClient(app) as client:
        register(client, 900)
        register(client, 5)

        async def seed(session):
            user = await make_user(session)
            post = await _post(session, user, likes_count=2)
            await group_service.ensure(session, -3001, "Guruh", "uz")
            return post.id

        post_id = run(hub, seed)
        assert client.get("/api/admin/growth", headers=H(5)).status_code in (401, 403)
        data = client.get("/api/admin/growth", headers=H(900)).json()
        assert data["channel"]["enabled"] and [c["id"] for c in data["channel"]["candidates"]] == [post_id]
        assert data["groups"]["active"] == 1 and data["inline"] == {"polls": 0, "votes": 0}
        assert set(data["streaks"]) >= {"live", "longest"} and set(data["referrals"]) >= {"invited", "qualified", "gifts"}

        assert client.post(f"/api/admin/growth/channel/{post_id}/post", headers=H(5)).status_code in (401, 403)
        assert client.post(f"/api/admin/growth/channel/{post_id}/post", headers=H(900)).json() == {"ok": True}
        assert len(notifier.bot.sent) == 1
        again = client.post(f"/api/admin/growth/channel/{post_id}/post", headers=H(900))
        assert again.status_code == 409
        assert client.post("/api/admin/growth/channel/999999/skip", headers=H(900)).status_code == 404
        data = client.get("/api/admin/growth", headers=H(900)).json()
        assert data["channel"]["posted"] == 1 and data["channel"]["candidates"] == []


# ------------------------------------------------------------ texts

KEY_RE = re.compile(r"""\bt\(\s*[a-z_.]+\s*,\s*"([a-z0-9_]+)"\s*[,)]""")
NEW_MODULES = ("app/bot/handlers/group.py", "app/bot/handlers/inline_mode.py", "app/bot/engagement.py",
               "app/services/channel_service.py", "app/services/inline_poll_service.py", "app/bot/keyboards/inline.py",
               "app/webapp/server.py", "app/bot/main.py")


def test_bot_texts_used_by_v8_exist_everywhere():
    used = set()
    for name in NEW_MODULES:
        used |= set(KEY_RE.findall((ROOT / name).read_text(encoding="utf-8")))
    assert {"group_welcome", "poll_footer", "channel_post", "btn_group_report"} <= used
    for lang, data in LOCALES.items():
        missing = sorted(k for k in used if k not in data)
        assert not missing, (lang, missing)


def test_app_texts_used_by_v8_exist_everywhere():
    used = set()
    for name in ("app.js", "me.js", "admin.js"):
        src = (ROOT / "app/webapp/static" / name).read_text(encoding="utf-8")
        used |= {k for k in re.findall(r"['\"](app_[a-z0-9_]+)['\"]", src)
                 if k.startswith(("app_streak", "app_milestone", "app_admin_growth", "app_admin_channel",
                                  "app_admin_groups", "app_err_channel"))}
    assert len(used) > 20
    for lang, data in LOCALES.items():
        missing = sorted(k for k in used if k not in data)
        assert not missing, (lang, missing)


def test_whats_new_and_privacy_mention_v8():
    from app.core import release

    assert float(release.APP_VERSION[1:]) >= 8  # v8 or a later release (v10.5 has a dot)
    for lang, data in LOCALES.items():
        assert "notify_whats_new_v8" in data and "(v8)" in data["privacy"]
        assert "{n}" in data["notify_streak_risk"] and "{days}" in data["notify_referral_milestone"]
