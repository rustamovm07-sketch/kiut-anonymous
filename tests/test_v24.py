"""v24: the Mafia game (rules, the Mini App game hosted by an admin, group games through the bot),
"only who won is kept" after every game, "gift to everyone", the KIUT Cabinet link, texts."""

from __future__ import annotations

import asyncio
import json
import random
import re
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.services import mafia_game as rules
from app.services.mafia_game import DAY, END, NIGHT, VOTE, Game, MafiaError, Player
from tests.test_features_api import RecordingNotifier
from tests.test_webapp import H, make_web, register

ROOT = Path(__file__).resolve().parents[1]
LOCALES = {lang: json.loads((ROOT / "app/localization/locales" / f"{lang}.json").read_text(encoding="utf-8"))
           for lang in ("uz", "ru", "en")}
ADMIN = 777


# ------------------------------------------------------------------ the rules (no I/O)

def _game(roles: list[str]) -> Game:
    """A game with fixed roles: seat i+1 has roles[i]; uid = 100 + seat."""
    game = Game([Player(uid=100 + i + 1, seat=i + 1, name=f"P{i + 1}", role=r) for i, r in enumerate(roles)])
    game.start_night()
    return game


def test_role_plan_and_deal():
    assert sorted(rules.role_plan(4)) == sorted(["don", "detective", "civilian", "civilian"])
    assert rules.role_plan(5).count("doctor") == 1
    assert rules.role_plan(8).count("mafia") + rules.role_plan(8).count("don") == 2
    assert rules.role_plan(20).count("mafia") + 1 == 5
    with pytest.raises(MafiaError):
        rules.role_plan(3)
    game = Game([Player(uid=i, seat=0, name=str(i)) for i in range(1, 8)])
    game.deal(random.Random(3))
    assert sorted(p.seat for p in game.players) == list(range(1, 8))
    assert game.phase == NIGHT and game.round == 1 and len(game.alive_with("don")) == 1
    assert game.events[0]["k"] == "start" and game.events[0]["mafia"] == 2


def test_night_kill_heal_check_and_don_decides():
    game = _game(["don", "mafia", "doctor", "detective", "civilian", "civilian", "civilian"])
    don, mafia, doctor, det = (game.by_seat(s) for s in (1, 2, 3, 4))
    with pytest.raises(MafiaError):
        game.act(mafia.uid, 1)  # the mafia cannot pick their own
    with pytest.raises(MafiaError):
        game.act(game.by_seat(5).uid, 6)  # a civilian has no night move
    game.act(mafia.uid, 5)
    assert not game.night_done()
    game.act(don.uid, 6)  # the Don's choice is the kill
    game.act(doctor.uid, 5)  # saves the wrong one
    res = game.act(det.uid, 2)
    assert res == {"check": 2}  # the answer comes in the morning
    with pytest.raises(MafiaError):
        game.act(det.uid, 1)  # one check a night
    assert game.night_done()
    game.advance()
    assert not game.by_seat(6).alive and game.by_seat(5).alive
    assert game.checks == [(1, 2, "mafia")] and game.notes[-1] == {"uid": det.uid, "k": "check", "round": 1, "seat": 2,
                                                                     "name": "P2", "role": "mafia"}
    assert game.phase == DAY and [e["k"] for e in game.events[-2:]] == ["kill", "day"]
    assert game.events[-2]["role"] == "civilian"


def test_doctor_saves_and_not_twice():
    game = _game(["don", "doctor", "detective", "civilian", "civilian"])
    game.act(101, 4)
    game.act(102, 4)
    game.act(103, 1)
    game.advance()
    assert game.by_seat(4).alive and game.events[-2]["k"] == "saved"
    game.advance()  # day -> vote
    game.vote(101, 0)
    game.advance()  # vote -> nobody out -> night 2
    assert game.phase == NIGHT and game.round == 2
    with pytest.raises(MafiaError):
        game.act(102, 4)  # same person two nights in a row
    game.act(102, 2)  # self is fine


def test_vote_rules_and_wins():
    game = _game(["don", "detective", "civilian", "civilian", "civilian"])
    game.advance()  # night without moves: quiet
    assert game.events[-2]["k"] == "quiet"
    game.advance()  # -> vote
    assert game.phase == VOTE
    with pytest.raises(MafiaError):
        game.vote(101, 1)  # not yourself
    game.vote(102, 1)
    game.vote(103, 1)
    game.vote(104, 3)
    game.vote(105, 0)
    assert game.tally() == {1: 2, 3: 1, 0: 1}
    game.advance()
    assert game.phase == END and game.winner == rules.TOWN  # the Don was the only mafia
    assert {p.seat for p in game.winners()} == {2, 3, 4, 5}

    tie = _game(["don", "mafia", "detective", "civilian", "civilian", "civilian"])
    tie.advance()
    tie.advance()
    tie.vote(103, 1)
    tie.vote(104, 2)
    tie.advance()  # 1 : 1 -> nobody
    assert tie.events[-2]["k"] == "no_lynch" and tie.phase == NIGHT

    mafia_win = _game(["don", "detective", "civilian", "civilian"])
    mafia_win.act(101, 3)
    mafia_win.act(102, 1)
    mafia_win.advance()  # 1 mafia vs 2 others: on
    assert mafia_win.phase == DAY
    mafia_win.advance()
    mafia_win.vote(101, 2)
    mafia_win.vote(104, 2)
    mafia_win.advance()  # the detective is voted out: 1 vs 1 -> mafia wins
    assert mafia_win.winner == rules.MAFIA and [p.seat for p in mafia_win.winners()] == [1]


def test_kick_and_draw_after_max_rounds():
    game = _game(["don", "mafia", "detective", "doctor", "civilian", "civilian", "civilian"])
    game.kick(1)
    assert not game.by_seat(1).alive and game.by_seat(1).kicked and game.events[-1]["k"] == "kicked"
    game.kick(2)
    assert game.winner == rules.TOWN and 1 not in {p.seat for p in game.winners()}
    long = _game(["don", "doctor", "detective", "civilian", "civilian"])
    for _ in range(rules.MAX_ROUNDS):
        long.act(101, 4)
        long.act(102, 4 if long.last_heal != 4 else 5)
        if long.last_heal == 4:
            long.kills[101] = 5
        long.advance()
        if long.phase == END:
            break
        long.advance()
        long.advance()  # nobody votes
    assert long.phase == END


# ------------------------------------------------------------------ the Mini App game

def _roles(app) -> dict[int, str]:
    room = app.state.mafia.rooms["app"]
    return {p.uid: p.role for p in room.game.players}


def test_app_game_host_privacy_rewards_and_cleanup(tmp_path):
    from app.database.models import MafiaGame, MafiaPlayer, User

    notifier = RecordingNotifier()
    app, _ = make_web(tmp_path, notifier=notifier, admin_ids=str(ADMIN))
    with TestClient(app) as client:
        register(client, ADMIN)
        moderator = register(client, 6)
        client.post(f"/api/admin/users/{moderator['id']}/role", headers=H(ADMIN), json={"role": "moderator"})
        players = [register(client, tg) for tg in (11, 12, 13, 14, 15, 16)]
        engine = app.state.mafia
        engine.rng = random.Random(7)

        assert client.get("/api/mafia", headers=H(11)).json()["game"] is None
        body = {"title": "Juma Mafia", "reward_points": 5000, "reward_premium_days": 3, "play_points": 100,
                "night": 60, "day": 90, "vote": 45, "max_players": 10}
        assert client.post("/api/admin/mafia", headers=H(6), json=body).status_code == 403  # admins only
        assert client.post("/api/admin/mafia", headers=H(11), json=body).status_code == 403
        assert client.post("/api/admin/mafia", headers=H(ADMIN), json={**body, "night": 5}).json()["detail"] == "mafia_bad_settings"
        assert client.post("/api/admin/mafia", headers=H(ADMIN), json={**body, "reward_gift": "nope"}).status_code == 400
        st = client.post("/api/admin/mafia", headers=H(ADMIN), json=body).json()
        assert st["game"]["status"] == "lobby" and st["host"]
        assert client.post("/api/admin/mafia", headers=H(ADMIN), json=body).json()["detail"] == "mafia_exists"

        for tg in (11, 12, 13):
            assert client.post("/api/mafia/join", headers=H(tg), json={}).status_code == 200
        assert client.post("/api/mafia/join", headers=H(11), json={}).json()["detail"] == "mafia_joined"
        assert client.post("/api/admin/mafia/start", headers=H(ADMIN), json={}).json()["detail"] == "mafia_few_players"
        for tg in (14, 15, 16):
            client.post("/api/mafia/join", headers=H(tg), json={})
        assert client.post("/api/mafia/leave", headers=H(16), json={}).status_code == 200
        client.post("/api/mafia/join", headers=H(16), json={})
        lobby = client.get("/api/mafia", headers=H(11)).json()
        assert lobby["game"]["players_n"] == 6 and all("role" not in p for p in lobby["players"])
        r = client.post("/api/mafia/say", headers=H(11), json={"text": "salom hammaga"})
        assert r.status_code == 200 and r.json()["msg"]["ch"] == "all"
        assert client.post("/api/mafia/say", headers=H(11), json={"text": "t.me/spam"}).json()["detail"] == "links_blocked"

        st = client.post("/api/admin/mafia/start", headers=H(ADMIN), json={}).json()
        assert st["game"]["status"] == "running" and st["game"]["phase"] == "night"
        assert st["host_view"] and all("role" in p for p in st["players"])  # the host (not playing) sees all
        assert client.post("/api/mafia/join", headers=H(ADMIN), json={}).json()["detail"] == "mafia_no_game"
        roles = _roles(app)
        ids = {p["id"]: p for p in players}
        tg_of = {u["id"]: tg for u, tg in zip(players, (11, 12, 13, 14, 15, 16))}
        by_role = {}
        for uid, role in roles.items():
            by_role.setdefault(role, []).append(uid)
        assert sorted(roles.values()) == sorted(rules.role_plan(6))

        # privacy: a civilian sees only their own role; the mafia sees the team; nobody sees the detective
        civ = by_role["civilian"][0]
        view = client.get("/api/mafia", headers=H(tg_of[civ])).json()
        assert [p for p in view["players"] if "role" in p] == [p for p in view["players"] if p["me"]]
        assert view["me"]["role"] == "civilian" and view["me"]["action"] is None
        don = by_role["don"][0]
        mafia_mate = by_role["mafia"][0]
        dview = client.get("/api/mafia", headers=H(tg_of[don])).json()
        assert {p["role"] for p in dview["players"] if "role" in p} == {"don", "mafia"}
        assert client.get("/api/mafia", headers=H(6)).json()["players"][0].get("role") is None  # a moderator is no host

        # night: chat only for the mafia, moves
        assert client.post("/api/mafia/say", headers=H(tg_of[civ]), json={"text": "hey"}).json()["detail"] == "mafia_silent"
        assert client.post("/api/mafia/say", headers=H(tg_of[don]), json={"text": "kimni?"}).json()["msg"]["ch"] == "mafia"
        assert all(m["ch"] != "mafia" for m in client.get("/api/mafia", headers=H(tg_of[civ])).json()["chat"])
        assert any(m["ch"] == "mafia" for m in client.get("/api/mafia", headers=H(tg_of[mafia_mate])).json()["chat"])
        seat_of = {p.uid: p.seat for p in app.state.mafia.rooms["app"].game.players}
        det = by_role["detective"][0]
        res = client.post("/api/mafia/act", headers=H(tg_of[det]), json={"seat": seat_of[don]}).json()
        assert res["move"] == {"check": seat_of[don]}  # the answer comes in the morning
        assert client.post("/api/mafia/act", headers=H(tg_of[civ]), json={"seat": seat_of[don]}).json()["detail"] == "mafia_no_action"
        client.post("/api/mafia/act", headers=H(tg_of[don]), json={"seat": seat_of[det]})
        st = client.post("/api/admin/mafia/next", headers=H(ADMIN), json={}).json()  # the host skips the rest
        assert st["game"]["phase"] == "day"
        dead = next(p for p in client.get("/api/mafia", headers=H(tg_of[civ])).json()["players"] if not p["alive"])
        assert dead["seat"] == seat_of[det] and dead["role"] == "detective"  # the dead show their role

        # day -> vote: the town votes the Don out, then the last mafia
        client.post("/api/admin/mafia/extend", headers=H(ADMIN), json={"seconds": 30})
        client.post("/api/admin/mafia/next", headers=H(ADMIN), json={})
        alive = [uid for uid in roles if uid != det]
        for uid in alive:
            if uid != don:
                client.post("/api/mafia/vote", headers=H(tg_of[uid]), json={"seat": seat_of[don]})
        v = client.get("/api/mafia", headers=H(tg_of[civ])).json()
        assert next(p for p in v["players"] if p["seat"] == seat_of[don])["votes"] == len(alive) - 1
        client.post("/api/admin/mafia/next", headers=H(ADMIN), json={})
        st = client.get("/api/mafia", headers=H(tg_of[civ])).json()
        assert st["game"]["phase"] == "night" and st["game"]["mafia_n"] == 1
        client.post("/api/admin/mafia/kick", headers=H(ADMIN), json={"seat": seat_of[mafia_mate]})  # the host takes the last mafia out
        end = client.get("/api/mafia", headers=H(tg_of[civ])).json()
        assert end["game"]["status"] == "finished" and end["result"]["winner"] == "town"
        assert end["players"] == [] and end["chat"] == [] and end["events"] == []  # nothing left to see but the winners
        winners = {w["seat"] for w in end["result"]["winners"]}
        assert winners == {seat_of[u] for u, r in roles.items() if r in ("civilian", "doctor", "detective")}
        assert end["result"]["paid"] == {"points": 5100, "days": 3, "gift": ""}
        assert client.post("/api/mafia/say", headers=H(tg_of[civ]), json={"text": "gg"}).status_code == 409
        for _ in range(100):  # the result messages go out in the background
            if ("user", don, "notify_mafia_lost") in notifier.calls:
                break
            time.sleep(0.02)

    async def check():
        async with app.state.deps.session_factory() as s:
            game = await s.scalar(select(MafiaGame))
            rows = list((await s.execute(select(MafiaPlayer))).scalars())
            points = {u.id: (u.points, u.premium_until) for u in (await s.execute(select(User))).scalars()}
        return game, rows, points

    game, rows, points = asyncio.run(check())
    town = {u for u, r in roles.items() if r in ("civilian", "doctor", "detective")}
    assert game.status == "finished" and game.winner == "town"
    assert {r.user_id for r in rows} == town  # only who won is kept ...
    assert all(r.role == "" and r.won for r in rows)  # ... without roles
    assert points[don][1] is None  # the losers got no Premium ...
    assert all(points[u][1] is not None for u in town)
    assert ("user", civ, "notify_mafia_won") in notifier.calls and ("user", don, "notify_mafia_lost") in notifier.calls


def test_cancel_deletes_the_game(tmp_path):
    from app.database.models import MafiaGame, MafiaPlayer

    app, _ = make_web(tmp_path, admin_ids=str(ADMIN))
    with TestClient(app) as client:
        register(client, ADMIN)
        for tg in (21, 22, 23, 24):
            register(client, tg)
        client.post("/api/admin/mafia", headers=H(ADMIN), json={})
        for tg in (21, 22, 23, 24):
            client.post("/api/mafia/join", headers=H(tg), json={})
        client.post("/api/admin/mafia/start", headers=H(ADMIN), json={})
        st = client.post("/api/admin/mafia/cancel", headers=H(ADMIN), json={}).json()
        assert st["result"]["cancelled"] and st["players"] == []
        # a new game can be opened right away
        assert client.post("/api/admin/mafia", headers=H(ADMIN), json={}).json()["game"]["status"] == "lobby"
        assert client.get("/api/admin/mafia", headers=H(ADMIN)).json()["history"] == []

    async def count():
        async with app.state.deps.session_factory() as s:
            return (await s.scalar(select(func.count(MafiaGame.id))), await s.scalar(select(func.count(MafiaPlayer.id))))

    assert asyncio.run(count()) == (1, 0)  # only the new, empty lobby


# ------------------------------------------------------------------ group games (bot)

class _Msg:
    def __init__(self, chat_id, message_id):
        self.chat = type("C", (), {"id": chat_id})()
        self.message_id = message_id


class FakeBot:
    def __init__(self):
        self.ids = 0
        self.sent: list[tuple[int, int, str]] = []
        self.deleted: list[tuple[int, int]] = []
        self.edits = 0

    async def send_message(self, chat_id, text, reply_markup=None, **kw):
        self.ids += 1
        self.sent.append((chat_id, self.ids, text))
        return _Msg(chat_id, self.ids)

    async def edit_message_text(self, **kw):
        self.edits += 1

    async def delete_message(self, chat_id, message_id):
        self.deleted.append((chat_id, message_id))


@pytest.mark.asyncio
async def test_group_game_messages_rewards_and_cleanup(session_factory, monkeypatch):
    from app.bot import mafia_group
    from app.database.models import MafiaGame, MafiaPlayer, User
    from app.services.mafia_service import GROUP_DEFAULTS, MafiaEngine, room_of_chat
    from tests.conftest import make_user

    monkeypatch.setattr(mafia_group, "EDIT_GAP", 0.01)
    async with session_factory() as s:
        users = [await make_user(s) for _ in range(5)]
    from app.core.config import Settings

    engine = MafiaEngine(session_factory, Settings(bot_token="123456:TEST-TOKEN", database_url="sqlite+aiosqlite://"))
    engine.rng = random.Random(1)
    bot = FakeBot()
    chat = -100777
    key = room_of_chat(chat)
    front = mafia_group.GroupFront(engine, bot, chat, "uz", "kiut_bot")
    cfg = dict(GROUP_DEFAULTS, title="Guruh", reward_points=0, reward_premium_days=0, reward_gift="", play_points=0)
    await engine.create(key, cfg, chat_id=chat, front=front, creator_tg=1)
    for u in users:
        assert await front.hello(u.telegram_id, "uz")
        front.register(u.id, u.telegram_id, "uz")
        await engine.join(key, u, f"Ism{u.id}")
    room = await engine.start(key)
    await asyncio.sleep(0.05)
    dms = {tg for tg, _, _ in bot.sent if tg > 0}
    assert dms == {u.telegram_id for u in users}  # roles in private
    assert any("Sizning rolingiz" in text for _, _, text in bot.sent)
    # play: the town votes out the Don on day 1
    game = room.game
    don = game.alive_with("don")[0]
    await engine.next_phase(key)  # night -> day
    await engine.next_phase(key)  # day -> vote
    await asyncio.sleep(0.05)
    assert any("Ovoz berish" in text for c, _, text in bot.sent if c == chat)
    for p in game.alive():
        if p.uid != don.uid:
            await engine.vote(key, p.uid, don.seat)
    await engine.next_phase(key)
    for _ in range(300):  # the clean-up deletes message by message, then posts the result
        await asyncio.sleep(0.02)
        if room.result is not None and "Oʻyin tugadi" in bot.sent[-1][2]:
            break
    final = bot.sent[-1]
    assert final[0] == chat and "Oʻyin tugadi" in final[2]
    kept = {(final[0], final[1])}
    sent_ids = {(c, i) for c, i, _ in bot.sent} - kept
    assert sent_ids <= set(bot.deleted)  # every game message (group + private) is deleted
    async with session_factory() as s:
        rows = list((await s.execute(select(MafiaPlayer))).scalars())
        game_row = await s.scalar(select(MafiaGame))
        pts = {u.id: u.points for u in (await s.execute(select(User))).scalars()}
    assert game_row.winner == "town" and game_row.chat_id == chat
    assert {r.user_id for r in rows} == {p.uid for p in game.players if p.uid != don.uid}
    assert all(pts[r.user_id] >= 200 for r in rows) and pts[don.uid] < 200  # group winner points (5 players)
    await engine.shutdown()


@pytest.mark.asyncio
async def test_bot_hosts_auto_start_and_admin_reveal(session_factory):
    """The owner's rules: no person has to host - the lobby starts by itself; an admin sees every
    role whenever they want (a switch while playing)."""
    from app.core.config import Settings
    from app.services.mafia_service import APP, FULL_START, MafiaEngine, settings_of
    from tests.conftest import make_user

    async with session_factory() as s:
        users = [await make_user(s) for _ in range(5)]
    engine = MafiaEngine(session_factory, Settings(bot_token="123456:TEST-TOKEN", database_url="sqlite+aiosqlite://"))
    room = await engine.create(APP, settings_of({"auto_start": 60, "max_players": 5}))
    for u in users[:3]:
        await engine.join(APP, u)
    assert room.ends_at is None  # too few: no countdown
    await engine.join(APP, users[3])
    assert room.ends_at is not None and 55 < room.ends_at - time.time() <= 60
    await engine.leave(APP, users[3].id)
    assert room.ends_at is None  # someone left: the countdown stops
    await engine.join(APP, users[3])
    await engine.join(APP, users[4])  # full: almost at once
    assert room.ends_at - time.time() <= FULL_START
    room.ends_at = time.time() + 0.05
    engine._wake(room)
    for _ in range(100):
        await asyncio.sleep(0.02)
        if room.status == "running":
            break
    assert room.status == "running" and room.game.phase == NIGHT  # the bot started it

    admin = users[0]  # an admin who plays
    hidden = engine.view(room, admin.id, host=True)
    assert not hidden["host_view"] and sum("role" in p for p in hidden["players"]) < 5
    engine.set_reveal(admin.id, True)
    shown = engine.view(room, admin.id, host=True)
    assert shown["host_view"] and all("role" in p for p in shown["players"])
    assert not engine.view(room, users[1].id, host=False)["host_view"]  # never for others
    await engine.shutdown()


@pytest.mark.asyncio
async def test_next_starts_lobby_and_sweep_cleans_stale_group_lobby(session_factory, monkeypatch):
    from app.bot import mafia_group
    from app.core.config import Settings
    from app.database.models import MafiaGame
    from app.services.mafia_service import GROUP_DEFAULTS, GROUP_LOBBY_TTL, MafiaEngine, room_of_chat
    from tests.conftest import make_user

    monkeypatch.setattr(mafia_group, "EDIT_GAP", 0.01)
    async with session_factory() as s:
        users = [await make_user(s) for _ in range(4)]
    engine = MafiaEngine(session_factory, Settings(bot_token="123456:TEST-TOKEN", database_url="sqlite+aiosqlite://"))
    cfg = dict(GROUP_DEFAULTS, title="G", reward_points=0, reward_premium_days=0, reward_gift="", play_points=0)

    # /mafia_next in the lobby starts the game at once
    key = room_of_chat(-1001)
    room = await engine.create(key, cfg, chat_id=-1001, front=mafia_group.GroupFront(engine, FakeBot(), -1001, "uz"))
    for u in users:
        await engine.join(key, u)
    await engine.next_phase(key)
    assert room.status == "running"

    # a registration nobody started is cancelled after GROUP_LOBBY_TTL: messages deleted, the row too
    bot = FakeBot()
    key2 = room_of_chat(-1002)
    stale = await engine.create(key2, cfg, chat_id=-1002, front=mafia_group.GroupFront(engine, bot, -1002, "uz"))
    await asyncio.sleep(0.05)
    assert bot.sent  # the registration message
    stale.opened_at -= GROUP_LOBBY_TTL + 1
    await engine.sweep()
    for _ in range(100):
        await asyncio.sleep(0.02)
        if bot.deleted:
            break
    assert stale.status == "cancelled" and (-1002, bot.sent[0][1]) in bot.deleted
    async with session_factory() as s:
        assert await s.get(MafiaGame, stale.game_id) is None
    await engine.shutdown()


def test_bot_menu_and_help_mention_mafia():
    from app.bot.keyboards import inline

    markup = inline.main_menu("uz", "https://example.org/app")
    urls = [b.web_app.url for row in markup.inline_keyboard for b in row if b.web_app]
    assert any(u.endswith("go=mafia") for u in urls)
    for lang in ("uz", "ru", "en"):
        assert "/mafia" in LOCALES[lang]["bot_help"] and "/mafia" in LOCALES[lang]["group_help"]
        assert "/mafia" in LOCALES[lang]["group_welcome"]


# ------------------------------------------------------------------ gift to everyone

def test_gift_to_everyone(tmp_path):
    from app.database.models import MassGift, User

    app, _ = make_web(tmp_path, admin_ids=str(ADMIN))
    with TestClient(app) as client:
        register(client, ADMIN)
        mod = register(client, 6)
        client.post(f"/api/admin/users/{mod['id']}/role", headers=H(ADMIN), json={"role": "moderator"})
        for tg in (31, 32, 33):
            register(client, tg)
        assert client.get("/api/admin/gift-all", headers=H(6)).status_code == 403
        info = client.get("/api/admin/gift-all", headers=H(ADMIN)).json()
        assert info["count"] == 5 and info["segments"] == ["all", "active_7d", "free"]
        assert client.post("/api/admin/gift-all", headers=H(ADMIN), json={"days": 0, "points": 0}).json()["detail"] == "gift_bad_amount"
        assert client.post("/api/admin/gift-all", headers=H(ADMIN), json={"days": 999}).json()["detail"] == "gift_bad_amount"
        before = client.get("/api/me/rewards", headers=H(31)).json()["points"]
        r = client.post("/api/admin/gift-all", headers=H(ADMIN), json={"days": 7, "points": 1000, "segment": "all"})
        assert r.status_code == 200, r.text
        for _ in range(100):
            runs = client.get("/api/admin/gift-all", headers=H(ADMIN)).json()["runs"]
            if runs[0]["status"] == "done":
                break
            time.sleep(0.05)
        assert runs[0]["status"] == "done" and runs[0]["done"] == 5
        assert client.get("/api/me/rewards", headers=H(31)).json()["points"] == before + 1000
        assert client.get("/api/profile", headers=H(32)).json()["user"]["premium"]

    async def check():
        async with app.state.deps.session_factory() as s:
            g = await s.scalar(select(MassGift))
            return g.last_user_id, max(u.id for u in (await s.execute(select(User))).scalars())

    last, top = asyncio.run(check())
    assert last == top  # moved forward with the gifts (a restart continues from here)


# ------------------------------------------------------------------ v24 audit: protection, admin tools

def test_guard_rules():
    from app.core.guard import Guard, mask

    g = Guard(per_minute=5, auth_fail_limit=2, block_seconds=60)
    assert all(g.hit("1.1.1.1") for _ in range(5))
    assert not g.hit("1.1.1.1") and g.blocked("1.1.1.1")  # flood -> blocked
    assert g.stats()["blocked"][0]["reason"] == "flood" and g.stats()["flood_1h"] == 1
    assert g.unblock("1.1.1.1") and not g.blocked("1.1.1.1")
    for _ in range(3):
        g.auth_failed("2.2.2.2")
    assert g.blocked("2.2.2.2") and g.stats()["auth_fail_1h"] == 3
    assert g.hit("3.3.3.3") and not g.blocked("3.3.3.3")  # others are not touched
    assert mask("token 123456789:AAAbbbCCCdddEEEfffGGGhhhIIIjjjKKK0 leaked") == "token <token> leaked"


def test_protection_admin_security_logs_and_broadcast_test(tmp_path):
    bot = FakeBot()
    notifier = RecordingNotifier(bot)
    app, _ = make_web(tmp_path, notifier=notifier, admin_ids=str(ADMIN), guard_auth_fails_per_minute=5)
    with TestClient(app) as client:
        register(client, ADMIN)
        mod = register(client, 6)
        client.post(f"/api/admin/users/{mod['id']}/role", headers=H(ADMIN), json={"role": "moderator"})

        # a too large request is refused before it is read
        r = client.post("/api/mafia/say", headers=H(ADMIN), content=b"x" * (12 * 1024 * 1024 + 1))
        assert r.status_code == 413
        # the admin "Security" section (admins only)
        assert client.get("/api/admin/system", headers=H(6)).status_code == 403
        sysinfo = client.get("/api/admin/system", headers=H(ADMIN)).json()
        assert sysinfo["version"] and sysinfo["guard"]["too_big_1h"] == 1 and isinstance(sysinfo["errors_24h"], int)
        assert sysinfo["settings"]["dev_mode"] is True and "disk" in sysinfo and "backups" in sysinfo

        # many rejected logins from one address -> the address is blocked, the admin unblocks it
        for _ in range(6):
            assert client.get("/api/profile", headers={"Authorization": "tma bad"}).status_code == 401
        r = client.get("/api/profile", headers=H(ADMIN))
        assert r.status_code == 429 and r.json()["detail"] == "blocked"
        app.state.guard.unblock("testclient")
        blocked = client.get("/api/admin/system", headers=H(ADMIN)).json()["guard"]
        assert blocked["auth_fail_1h"] >= 6 and blocked["blocked"] == []
        assert client.post("/api/admin/system/unblock", headers=H(ADMIN), json={"ip": "9.9.9.9"}).json() == {"ok": False}

        # broadcast: try it on yourself first (exactly as typed, with the chosen button)
        r = client.post("/api/admin/broadcasts/test", headers=H(ADMIN), json={"texts": {"uz": "Salom <b>hammaga</b>"}, "button": "mafia"})
        assert r.json() == {"ok": True}
        assert bot.sent[-1][0] == ADMIN and bot.sent[-1][2] == "Salom <b>hammaga</b>"
        assert client.post("/api/admin/broadcasts/test", headers=H(ADMIN), json={"texts": {"uz": "x"}, "button": "hack"}).status_code == 400
        assert client.post("/api/admin/broadcasts/test", headers=H(6), json={"texts": {"uz": "x"}}).status_code == 403

        # admin log: search and "load more"
        found = client.get("/api/admin/logs?q=unblock", headers=H(ADMIN)).json()
        assert found["items"] and all("unblock" in i["action"] for i in found["items"]) and found["next"] is None
        assert client.get("/api/admin/logs?q=set_role", headers=H(ADMIN)).json()["items"][0]["target"] == mod["id"]


def test_ws_connections_per_user_capped(tmp_path):
    from starlette.websockets import WebSocketDisconnect

    from app.webapp.hub import MAX_CONNS_PER_USER
    from tests.test_webapp import close, connect

    app, _ = make_web(tmp_path)
    with TestClient(app) as client:
        register(client, 41)
        socks = [connect(client, 41) for _ in range(MAX_CONNS_PER_USER)]
        extra = connect(client, 41)  # one too many: the oldest socket is closed
        with pytest.raises(WebSocketDisconnect) as exc:
            socks[0][1].receive_json()
        assert exc.value.code == 4003
        close(*[s[0] for s in socks], extra[0])  # the closed one too (its client side must end)


# ------------------------------------------------------------------ texts, links, assets

def test_texts_commands_and_assets():
    keys = [k for k in LOCALES["uz"] if k.startswith(("app_mf_", "mafia_", "notify_mafia_", "app_gift_", "app_cab_"))]
    assert len(keys) > 150
    for lang in ("ru", "en"):
        missing = [k for k in keys if k not in LOCALES[lang]]
        assert not missing, (lang, missing[:5])
    for key in keys:
        uz = LOCALES["uz"][key]
        assert "'" not in uz and "`" not in uz, key  # oʻ / gʻ / ʼ in Uzbek
        if key.startswith("app_"):
            assert "<b>" not in uz, key  # the app shows plain text
        names = set(re.findall(r"{(\w+)}", uz))
        for lang in ("ru", "en"):
            assert set(re.findall(r"{(\w+)}", LOCALES[lang][key])) == names, (lang, key)
    for role in rules.MAFIA_TEAM + ("doctor", "detective", "civilian"):
        assert LOCALES["uz"][f"app_mf_role_{role}"] and LOCALES["uz"][f"mafia_hint_{role}"]
    for code in ("mafia_exists", "mafia_busy", "mafia_full", "mafia_few_players", "mafia_bad_target", "mafia_heal_twice",
                 "mafia_checked", "mafia_silent", "gift_bad_amount", "gift_running"):
        assert f"app_err_{code}" in LOCALES["en"]
    html = (ROOT / "app/webapp/static/index.html").read_text(encoding="utf-8")
    assert "mafia.js?v=" in html and "mafia.css?v=" in html and 'id="home-mafia"' in html
    assert len(set(re.findall(r"\?v=(\d+)", html))) == 1
    planner = (ROOT / "app/webapp/static/planner.js").read_text(encoding="utf-8")
    assert "https://cabinet.kiut.uz/app/" in planner and "uz.newcabinet.kiut" in planner
    main = (ROOT / "app/bot/main.py").read_text(encoding="utf-8")
    assert '"mafia", "mafia_top", "mafia_next", "mafia_stop"' in main
    for name in ("mafia", "group_mafia", "group_mafia_next", "group_mafia_stop"):
        assert f"cmd_{name}" in LOCALES["ru"]
