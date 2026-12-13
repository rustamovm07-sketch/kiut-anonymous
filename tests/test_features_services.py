"""Community, polls, dating, rewards, billing and admin services."""

from __future__ import annotations

from datetime import timedelta

import pytest

from app.core.config import Settings
from app.core.text import contains_link, tashkent_date
from app.database.base import utcnow
from app.database.models import Payment, Post, Referral, Subscription
from app.services import (
    admin_service,
    billing_service,
    content_service,
    dating_service,
    rewards_service,
    user_service,
)
from app.services.errors import ServiceError
from tests.conftest import make_user


def settings(**kw) -> Settings:
    return Settings(bot_token="123456:TEST-TOKEN", **kw)


# ------------------------------------------------------------------ content

async def test_post_is_hidden_until_approved(session):
    s = settings(post_premoderation=True)
    author = await make_user(session)
    reader = await make_user(session)
    post = await content_service.create_post(session, s, author, "confession", "I love this university", None)
    assert post.status == "pending"
    assert await content_service.feed(session, reader, "confession", None) == []
    with pytest.raises(ServiceError):
        await content_service.get_visible_post(session, reader, post.id)

    await content_service.moderate(session, "post", post.id, True, admin_telegram_id=1)
    items = await content_service.feed(session, reader, "confession", None)
    assert [p.id for p, _ in items] == [post.id]
    # Second decision on the same post is ignored.
    assert await content_service.moderate(session, "post", post.id, False, 1) is None


async def test_post_validation_and_daily_limit(session):
    s = settings(post_daily_limit=2)
    user = await make_user(session)
    for bad, code in [("hi", "too_short"), ("x" * 2001, "too_long"), ("join t.me/spam now", "links_blocked")]:
        with pytest.raises(ServiceError) as err:
            await content_service.create_post(session, s, user, "confession", bad, None)
        assert err.value.code == code
    with pytest.raises(ServiceError):
        await content_service.create_post(session, s, user, "community", "valid text here", "no_such_section")
    await content_service.create_post(session, s, user, "question", "first question?", None)
    await content_service.create_post(session, s, user, "community", "second post text", "exams")
    with pytest.raises(ServiceError) as err:
        await content_service.create_post(session, s, user, "confession", "third post text", None)
    assert err.value.code == "daily_limit"


async def test_likes_comments_and_auto_hide(session):
    s = settings(content_auto_hide_reports=2)
    author = await make_user(session)
    a, b, c = [await make_user(session) for _ in range(3)]
    post = await content_service.create_post(session, s, author, "question", "Where is room 301?", None)
    await content_service.moderate(session, "post", post.id, True, 1)

    assert await content_service.toggle_like(session, a, post.id) == (True, 1)
    assert await content_service.toggle_like(session, b, post.id) == (True, 2)
    assert await content_service.toggle_like(session, a, post.id) == (False, 1)

    comment, refreshed = await content_service.add_comment(session, a, post.id, "Second floor")
    assert refreshed.comments_count == 1
    with pytest.raises(ServiceError):
        await content_service.add_comment(session, a, post.id, "see www.site.com")

    with pytest.raises(ServiceError):  # cannot report own content
        await content_service.report_content(session, s, author, "post", post.id, "spam")
    r1 = await content_service.report_content(session, s, a, "post", post.id, "spam")
    assert r1.status == "created" and not r1.hidden
    assert (await content_service.report_content(session, s, a, "post", post.id, "spam")).status == "duplicate"
    r2 = await content_service.report_content(session, s, c, "post", post.id, "abuse")
    assert r2.hidden
    await session.refresh(post)
    assert post.status == "hidden"
    assert await content_service.feed(session, b, "question", None) == []


async def test_poll_vote_once_and_results(session):
    s = settings()
    author = await make_user(session)
    voter = await make_user(session)
    with pytest.raises(ServiceError):
        await content_service.create_poll(session, s, author, "Best food?", ["Plov"], 1)
    poll = await content_service.create_poll(session, s, author, "Best food?", ["Plov", "Somsa", "plov"], 3)
    await content_service.moderate(session, "poll", poll.id, True, 1)
    views = await content_service.list_polls(session, voter)
    assert len(views) == 1 and len(views[0].options) == 2  # duplicate option removed
    option = views[0].options[1]
    view = await content_service.vote(session, voter, poll.id, option.id)
    assert view.voted_option == option.id and view.poll.total_votes == 1
    with pytest.raises(ServiceError) as err:
        await content_service.vote(session, voter, poll.id, option.id)
    assert err.value.code == "already_voted"


async def test_delete_account_removes_content(session):
    s = settings()
    user = await make_user(session)
    post = await content_service.create_post(session, s, user, "confession", "secret text here", None)
    post_id = post.id
    await user_service.delete_user(session, user)
    session.expire_all()
    assert (await session.get(Post, post_id)).status == "deleted"


def test_link_detection_blocks_handles():
    assert contains_link("write me @someuser")
    assert not contains_link("email me at 5 pm")


# ------------------------------------------------------------------- dating

def profile(nick: str, age: int = 20, **kw) -> dict:
    return {"nickname": nick, "age": age, "confirm_18": True, **kw}


async def test_dating_profile_validation(session):
    user = await make_user(session)
    for data, code in [
        ({**profile("Moon"), "confirm_18": False}, "age_confirm"),
        (profile("Moon", 17), "age"),
        (profile("M"), "nickname"),
        (profile("Moon", faculty="unknown"), "invalid"),
        (profile("Moon", bio="my insta @realname"), "links_blocked"),
    ]:
        with pytest.raises(ServiceError) as err:
            await dating_service.save_profile(session, user, data)
        assert err.value.code == code
    saved = await dating_service.save_profile(session, user, profile("Moon", 21, faculty="it"))
    assert saved.age == 21 and saved.faculty == "it"


async def test_dating_mutual_match_and_block(session):
    a, b, c = [await make_user(session) for _ in range(3)]
    pa = await dating_service.save_profile(session, a, profile("Alpha"))
    pb = await dating_service.save_profile(session, b, profile("Beta"))
    await dating_service.save_profile(session, c, profile("Gamma"))

    assert {p.id for p in await dating_service.candidates(session, a)} == {pb.id, pb.id + 1}
    first = await dating_service.rate(session, a, pb.id, True)
    assert not first.mutual
    assert pb.id not in {p.id for p in await dating_service.candidates(session, a)}  # rated -> not shown again
    assert await dating_service.count_likes_received(session, b) == 1
    assert [p.id for p in await dating_service.likes_received(session, b)] == [pa.id]

    second = await dating_service.rate(session, b, pa.id, True)
    assert second.mutual
    assert [p.id for p in await dating_service.matches(session, a)] == [pb.id]
    with pytest.raises(ServiceError):
        await dating_service.rate(session, a, pb.id, True)

    await dating_service.block(session, b, pa.id)
    assert await dating_service.matches(session, a) == []
    with pytest.raises(ServiceError):
        await dating_service.get_match_profile(session, a, pb.id)


async def test_hidden_profile_not_shown(session):
    a, b = await make_user(session), await make_user(session)
    await dating_service.save_profile(session, a, profile("Alpha"))
    await dating_service.save_profile(session, b, profile("Beta"))
    await dating_service.set_hidden(session, b, True)
    assert await dating_service.candidates(session, a) == []


# ------------------------------------------------------------------ rewards

async def test_daily_reward_and_streak(session):
    user = await make_user(session)
    now = utcnow()
    first = await rewards_service.claim_daily(session, user, now)
    assert first.claimed and first.streak == 1 and first.points == 10
    again = await rewards_service.claim_daily(session, user, now)
    assert not again.claimed
    second = await rewards_service.claim_daily(session, user, now + timedelta(days=1))
    assert second.streak == 2 and second.points == 15
    broken = await rewards_service.claim_daily(session, user, now + timedelta(days=3))
    assert broken.streak == 1
    assert user.points == 35


async def test_referral_qualifies_once_the_rules_are_accepted(session):
    s = settings(referral_bonus_points=100)
    referrer = await make_user(session)
    invited, _ = await user_service.get_or_create(session, 777_001, None, f"ref_{referrer.referral_code}")
    assert invited.referred_by_id == referrer.id
    # opened the bot but has not accepted the rules yet: nothing
    assert await rewards_service.qualify_referral(session, s, invited) is None
    invited.language = "uz"
    invited.terms_accepted_at = utcnow()
    await session.commit()

    # v8: the same day is enough
    result = await rewards_service.qualify_referral(session, s, invited)
    assert result is not None and result.referrer.points == 100
    assert await rewards_service.qualify_referral(session, s, invited) is None  # only once
    referral = await session.get(Referral, 1)
    assert referral.status == "qualified"


async def test_redeem_points_for_premium(session):
    # v20: a Premium week costs the same in points as in the shop (never below POINTS_PREMIUM_COST)
    s = settings(points_premium_cost=50, points_premium_days=7)
    cost, days = rewards_service.redeem_offer(s)
    assert cost >= 50 and days == 7
    user = await make_user(session, points=cost - 1)
    assert not await rewards_service.redeem_premium(session, s, user)
    user.points = cost + 10
    await session.commit()
    assert await rewards_service.redeem_premium(session, s, user)
    assert user.points == 10 and user.has_premium()


# ------------------------------------------------------------------ billing

async def test_payment_checks_and_idempotent_premium(session):
    s = settings(premium_stars_price=100, premium_days=30)
    user = await make_user(session)
    payload = billing_service.make_payload(user, "stars")

    ok = await billing_service.check_pre_checkout(session, s, user.telegram_id, payload, "XTR", 100)
    assert ok.ok
    for args in [(user.telegram_id, payload, "XTR", 1), (999, payload, "XTR", 100), (user.telegram_id, "junk", "XTR", 100)]:
        assert not (await billing_service.check_pre_checkout(session, s, *args)).ok
    card = await billing_service.check_pre_checkout(
        session, s, user.telegram_id, billing_service.make_payload(user, "card"), "UZS", 1_500_000
    )
    assert not card.ok  # card payments are disabled without a provider token

    first = await billing_service.record_payment(session, s, user.telegram_id, "charge-1", payload, "XTR", 100)
    assert first.user.has_premium() and not first.duplicate
    until = first.user.premium_until
    dup = await billing_service.record_payment(session, s, user.telegram_id, "charge-1", payload, "XTR", 100)
    assert dup.duplicate
    await session.refresh(user)
    assert user.premium_until == until
    second = await billing_service.record_payment(session, s, user.telegram_id, "charge-2", payload, "XTR", 100)
    assert second.user.premium_until - until == timedelta(days=30)
    from sqlalchemy import func, select

    assert await session.scalar(select(func.count(Payment.id))) == 2

    # 12-month plan: price checked against the plan, Premium extended by 12 x 30 days.
    yearly = billing_service.make_payload(user, "stars", "12m")
    assert not (await billing_service.check_pre_checkout(session, s, user.telegram_id, yearly, "XTR", 100)).ok
    assert (await billing_service.check_pre_checkout(session, s, user.telegram_id, yearly, "XTR", 720)).ok
    before = second.user.premium_until
    third = await billing_service.record_payment(session, s, user.telegram_id, "charge-3", yearly, "XTR", 720)
    assert third.user.premium_until - before == timedelta(days=360)
    assert third.payment.product == "premium_360d"
    # Payloads created before plans existed (4 parts) still mean one month.
    assert billing_service.parse_payload(f"p:{user.id}:stars:abc123") == (user.id, "stars", "1m")
    assert billing_service.parse_payload(f"p:{user.id}:stars:9y:abc123") is None
    assert await session.scalar(select(func.count(Subscription.id))) == 3
    assert (await billing_service.revenue(session)) == {"XTR": 920}


# -------------------------------------------------------------------- admin

async def test_roles_and_permissions(session):
    s = settings(admin_ids="555")
    owner = await make_user(session, telegram_id=555)
    mod = await make_user(session, role="moderator")
    plain = await make_user(session)
    assert admin_service.role_of(owner, s) == "admin"
    assert admin_service.can(mod, s, "moderate") and not admin_service.can(mod, s, "broadcast")
    assert not admin_service.can(plain, s, "stats")

    with pytest.raises(ServiceError):  # moderators cannot ban forever
        await admin_service.ban(session, s, mod, plain, "perm", "x")
    await admin_service.ban(session, s, mod, plain, "1d", "spam")
    assert plain.is_banned_now()
    with pytest.raises(ServiceError):  # nobody can touch an ADMIN_IDS admin
        await admin_service.ban(session, s, mod, owner, "1d", "x")
    with pytest.raises(ServiceError):
        await admin_service.set_role(session, s, mod, plain, "admin")
    await admin_service.set_role(session, s, owner, plain, "moderator")
    assert plain.role == "moderator"


async def test_resolve_content_report_removes_and_bans(session):
    s = settings(admin_ids="556", content_auto_hide_reports=5)
    owner = await make_user(session, telegram_id=556)
    author, reporter = await make_user(session), await make_user(session)
    post = await content_service.create_post(session, s, author, "confession", "something rude", None)
    await content_service.moderate(session, "post", post.id, True, 556)
    result = await content_service.report_content(session, s, reporter, "post", post.id, "abuse")
    reports = await admin_service.list_reports(session)
    assert reports[0]["preview"] == "something rude"
    ban = await admin_service.resolve_report(session, s, owner, result.report.id, "7d")
    assert ban is not None and ban.user.id == author.id
    await session.refresh(post)
    assert post.status == "deleted"
    assert await admin_service.list_reports(session) == []


async def test_broadcast_segments(session):
    s = settings(admin_ids="557")
    owner = await make_user(session, telegram_id=557)
    await make_user(session, language="ru")
    await make_user(session, language="ru", bot_blocked=True)
    assert await admin_service.segment_size(session, "lang_ru") == 1
    with pytest.raises(ServiceError):
        await admin_service.create_broadcast(session, s, owner, "all", {"uz": "   "})
    b = await admin_service.create_broadcast(session, s, owner, "all", {"uz": "Salom", "ru": "Привет"})
    assert b.total == 2
    with pytest.raises(ServiceError) as err:
        await admin_service.create_broadcast(session, s, owner, "all", {"uz": "Again"})
    assert err.value.code == "broadcast_running"


async def test_run_broadcast_sends_in_user_language(session_factory):
    s = settings(admin_ids="558")
    async with session_factory() as session:
        owner = await make_user(session, telegram_id=558)
        ru = await make_user(session, language="ru")
        en = await make_user(session, language="en")
        b = await admin_service.create_broadcast(session, s, owner, "all", {"uz": "Salom", "ru": "Привет"})
        targets = {owner.telegram_id: "Salom", ru.telegram_id: "Привет", en.telegram_id: "Salom"}
        bid = b.id

    class FakeBot:
        def __init__(self):
            self.sent = {}

        async def send_message(self, chat_id, text, **kwargs):
            self.sent[chat_id] = text

    bot = FakeBot()
    await admin_service.run_broadcast(bot, session_factory, bid, rate=30)
    assert bot.sent == targets
    async with session_factory() as session:
        from app.database.models import Broadcast

        done = await session.get(Broadcast, bid)
        assert done.status == "done" and done.sent == 3 and done.failed == 0


def test_tashkent_date_boundary():
    from datetime import datetime, timezone

    assert str(tashkent_date(datetime(2026, 1, 1, 19, 30, tzinfo=timezone.utc))) == "2026-01-02"
