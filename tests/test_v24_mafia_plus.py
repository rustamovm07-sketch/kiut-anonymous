"""v24.2 Mafia: the new roles (lover, maniac, suicide), the morning detective answer, last words,
everyone can open a game (and an admin turns it into a prize game), the leaderboard, the group
mafia chat in private, the texts."""

from __future__ import annotations

import asyncio
import json
import random
import re
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.services import mafia_game as rules
from app.services.mafia_game import DAY, END, NIGHT, Game, MafiaError, Player
from tests.test_webapp import H, make_web, register

ROOT = Path(__file__).resolve().parents[1]
LOCALES = {lang: json.loads((ROOT / "app/localization/locales" / f"{lang}.json").read_text(encoding="utf-8"))
           for lang in ("uz", "ru", "en")}
ADMIN = 777


def _game(roles: list[str]) -> Game:
    game = Game([Player(uid=100 + i + 1, seat=i + 1, name=f"P{i + 1}", role=r) for i, r in enumerate(roles)])
    game.start_night()
    return game


def test_role_plan_has_the_new_roles():
    assert "lover" not in rules.role_plan(6) and "lover" in rules.role_plan(7)
    assert "maniac" in rules.role_plan(8) and "suicide" in rules.role_plan(10)
    for n in range(rules.MIN_PLAYERS, rules.MAX_PLAYERS + 1):
        plan = rules.role_plan(n)
        assert len(plan) == n and plan.count("don") == 1
        mafia = sum(r in rules.MAFIA_TEAM for r in plan)
        assert mafia < n - mafia  # the mafia never starts as big as the rest


def test_lover_cancels_a_move_and_cannot_repeat():
    game = _game(["don", "mafia", "doctor", "detective", "lover", "civilian", "civilian"])
    game.act(101, 6)  # the Don wants 6
    game.act(105, 1)  # the lover keeps the Don busy -> the mafia (no Don pick) takes 7
    game.act(102, 7)
    game.act(104, 2)  # the detective checks 2
    game.act(103, 3)  # the doctor heals themself
    game.advance(random.Random(1))
    assert game.by_seat(6).alive and not game.by_seat(7).alive
    assert {"uid": 101, "k": "blocked", "round": 1} in game.notes
    game.advance()
    game.advance()  # nobody votes -> night 2
    with pytest.raises(MafiaError) as e:
        game.act(105, 1)
    assert e.value.code == "mafia_visit_twice"
    # the lover visits the detective: no answer this night
    game.act(105, 4)
    game.act(104, 1)
    game.advance(random.Random(1))
    assert all(r != 2 for r, _, _ in game.checks)


def test_maniac_kills_and_wins_alone():
    game = _game(["don", "maniac", "detective", "civilian", "civilian"])
    game.act(101, 3)
    game.act(102, 4)
    game.act(103, 1)
    game.advance()
    kills = [e for e in game.events if e["k"] == "kill"]
    assert {(e["seat"], e["by"]) for e in kills} == {(3, "mafia"), (4, "maniac")}
    assert game.phase == DAY  # 1 mafia < 1 town + 1 maniac: the game goes on
    game.advance()
    game.vote(101, 5)
    game.vote(102, 5)
    game.advance()  # the last civilian is voted out: 1 mafia >= 0 town + 1 maniac
    assert game.phase == END and game.winner == rules.MAFIA and [p.seat for p in game.winners()] == [1]
    solo = _game(["don", "maniac", "civilian", "civilian"])
    solo.kick(1)  # no mafia left; the maniac and 2 others: the game goes on
    assert solo.phase == NIGHT
    solo.act(102, 3)
    solo.advance()
    assert solo.winner == rules.MANIAC and [p.seat for p in solo.winners()] == [2]


def test_suicide_wins_alone_when_voted_out():
    game = _game(["don", "suicide", "detective", "civilian", "civilian", "civilian"])
    game.advance()
    game.advance()
    for uid in (101, 103, 104, 105):
        game.vote(uid, 2)
    game.advance()
    assert any(e["k"] == "suicide_win" for e in game.events) and game.by_seat(2).solo_win
    assert game.phase == NIGHT  # the game goes on
    game.kick(1)
    assert game.winner == rules.TOWN
    winners = {p.seat for p in game.winners()}
    assert 2 in winners and winners >= {3, 4, 5, 6}


def test_everyone_plays_last_words_upgrade_and_top(tmp_path):
    from app.services.mafia_service import APP

    app, _ = make_web(tmp_path, admin_ids=str(ADMIN))
    with TestClient(app) as client:
        register(client, ADMIN)
        for tg in (51, 52, 53, 54, 55):
            register(client, tg)
        engine = app.state.mafia
        engine.rng = random.Random(3)
        # a student opens a game with "Play"; others join with the same button
        st = client.post("/api/mafia/play", headers=H(51), json={}).json()
        assert st["game"]["status"] == "lobby" and st["game"]["community"] and st["me"]["seat"] == 1
        for tg in (52, 53):
            assert client.post("/api/mafia/play", headers=H(tg), json={}).json()["me"] is not None
        # the admin turns it into a prize game: the players stay
        st = client.post("/api/admin/mafia", headers=H(ADMIN), json={"reward_points": 1000, "max_players": 10}).json()
        assert not st["game"]["community"] and st["game"]["players_n"] == 3 and st["game"]["rewards"]["points"] == 1000
        # the admin plays too
        assert client.post("/api/mafia/join", headers=H(ADMIN), json={}).json()["me"] is not None
        client.post("/api/mafia/play", headers=H(54), json={})
        client.post("/api/admin/mafia/start", headers=H(ADMIN), json={})
        room = engine.rooms[APP]
        game = room.game
        assert game.phase == NIGHT and len(game.players) == 5
        assert client.get("/api/mafia", headers=H(ADMIN)).json()["host_view"] is False  # playing: off until switched on

        # night 1: the Don kills a town player -> that player has one last word
        don = game.alive_with("don")[0]
        victim = next(p for p in game.players if p.team == rules.TOWN)
        tg_of = {p.uid: tg for tg in (ADMIN, 51, 52, 53, 54) for p in game.players
                 if p.uid == client.get("/api/profile", headers=H(tg)).json()["user"]["id"]}
        client.post("/api/mafia/act", headers=H(tg_of[don.uid]), json={"seat": victim.seat})
        client.post("/api/admin/mafia/next", headers=H(ADMIN), json={})
        dead = client.get("/api/mafia", headers=H(tg_of[victim.uid])).json()
        assert dead["can_say"] == "last"
        msg = client.post("/api/mafia/say", headers=H(tg_of[victim.uid]), json={"text": "Men begunoh edim!"}).json()["msg"]
        assert msg.get("last") is True
        time.sleep(1.05)
        assert client.post("/api/mafia/say", headers=H(tg_of[victim.uid]), json={"text": "yana"}).status_code == 409  # once
        client.post("/api/admin/mafia/cancel", headers=H(ADMIN), json={})

        top = client.get("/api/mafia/top", headers=H(51)).json()
        assert top == {"items": [], "my_wins": 0}


@pytest.mark.asyncio
async def test_top_counts_kept_winners_and_group_mafia_chat(session_factory):
    from app.bot import mafia_group
    from app.core.config import Settings
    from app.database.models import MafiaGame, MafiaPlayer
    from app.services.mafia_service import GROUP_DEFAULTS, MafiaEngine, room_of_chat
    from tests.conftest import make_user
    from tests.test_v24 import FakeBot

    async with session_factory() as s:
        a, b = await make_user(s), await make_user(s)
        g1 = MafiaGame(status="finished", chat_id=-5, winner="town")
        g2 = MafiaGame(status="finished", chat_id=None, winner="mafia")
        s.add_all([g1, g2])
        await s.flush()
        s.add_all([MafiaPlayer(game_id=g1.id, user_id=a.id, name="Ali", won=True),
                   MafiaPlayer(game_id=g2.id, user_id=a.id, name="Ali", won=True),
                   MafiaPlayer(game_id=g2.id, user_id=b.id, name="Vali", won=True)])
        await s.commit()
    engine = MafiaEngine(session_factory, Settings(bot_token="123456:TEST-TOKEN", database_url="sqlite+aiosqlite://"))
    async with session_factory() as s:
        everyone = await engine.top(s, user_id=a.id)
        group = await engine.top(s, chat_id=-5)
    assert [(x["name"], x["wins"]) for x in everyone["items"]] == [("Ali", 2), ("Vali", 1)] and everyone["my_wins"] == 2
    assert [(x["name"], x["wins"]) for x in group["items"]] == [("Ali", 1)]

    # the group mafia chat: at night a mafia member's private text goes to the team mates
    async with session_factory() as s:
        users = [await make_user(s) for _ in range(6)]
    engine.rng = random.Random(5)
    bot = FakeBot()
    chat = -100555
    front = mafia_group.GroupFront(engine, bot, chat, "uz", "kiut_bot")
    key = room_of_chat(chat)
    await engine.create(key, dict(GROUP_DEFAULTS, title="G", reward_points=0, reward_premium_days=0, reward_gift="",
                                  play_points=0), chat_id=chat, front=front, creator_tg=1)
    for u in users:
        front.register(u.id, u.telegram_id, "uz")
        await engine.join(key, u, f"N{u.id}")
    room = await engine.start(key)
    mafia = room.game.alive_with(*rules.MAFIA_TEAM)
    assert len(mafia) == 2
    civ = next(p for p in room.game.players if p.team == rules.TOWN)
    assert await engine.group_text(civ.uid, "salom") is None  # not a mafia text
    assert await engine.group_text(mafia[0].uid, "3-ni olamiz") == "mafia"
    await asyncio.sleep(0.05)
    mate_tg = next(u.telegram_id for u in users if u.id == mafia[1].uid)
    assert any(c == mate_tg and "3-ni olamiz" in text for c, _, text in bot.sent)
    await engine.shutdown()


def test_texts_for_the_new_parts():
    for role in ("lover", "maniac", "suicide"):
        for prefix in ("mafia_role_", "mafia_hint_", "app_mf_role_", "app_mf_hint_role_"):
            assert LOCALES["uz"][prefix + role] and LOCALES["en"][prefix + role]
    keys = [k for k in LOCALES["uz"] if k.startswith(("app_mf_", "mafia_g_", "mafia_ev_"))]
    for key in keys:
        uz = LOCALES["uz"][key]
        assert "'" not in uz, key
        names = set(re.findall(r"{(\w+)}", uz))
        for lang in ("ru", "en"):
            assert set(re.findall(r"{(\w+)}", LOCALES[lang][key])) == names, (lang, key)
    js = (ROOT / "app/webapp/static/mafia.js").read_text(encoding="utf-8")
    for needed in ("/api/mafia/play", "/api/mafia/top", "roleReveal", "confetti", "phaseOverlay"):
        assert needed in js
