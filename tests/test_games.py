"""v9 chat games: secret answers that open when both picked, no repeated cards, texts."""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

from fastapi.testclient import TestClient

from app.webapp import hub as hub_mod
from tests.test_webapp import close, make_web, pair

ROOT = Path(__file__).resolve().parents[1]
LOCALES = {lang: json.loads((ROOT / "app/localization/locales" / f"{lang}.json").read_text(encoding="utf-8"))
           for lang in ("uz", "ru", "en")}


def recv(sock, kind, limit=12):
    for _ in range(limit):
        msg = sock.receive_json()
        if msg.get("type") == kind:
            return msg
    raise AssertionError(kind)


def start(a, b, game, **extra):
    a.send_json({"type": "game", "game": game, **extra})
    mine, theirs = recv(a, "game"), recv(b, "game")
    assert mine["id"] == theirs["id"] and mine["by"] == "you" and theirs["by"] == "partner"
    return mine


def test_match_answers_stay_secret_until_both_pick(tmp_path):
    app, hub = make_web(tmp_path)
    with TestClient(app) as client:
        ca, a, cb, b, match_id = pair(client)
        card = start(a, b, "match")
        assert card["game"] == "match" and 1 <= card["value"] <= hub_mod.DUO_GAMES["match"] and card["state"] == "open"
        a.send_json({"type": "duo_pick", "id": card["id"], "pick": "a"})
        assert recv(a, "duo") == {"type": "duo", "match_id": match_id, "id": card["id"], "state": "picked", "by": "you", "pick": "a"}
        told = recv(b, "duo")
        assert told["state"] == "picked" and told["by"] == "partner" and "pick" not in told  # still secret
        a.send_json({"type": "duo_pick", "id": card["id"], "pick": "c"})  # a second pick is ignored
        b.send_json({"type": "duo_pick", "id": card["id"], "pick": "x"})  # not an option: ignored
        b.send_json({"type": "duo_pick", "id": card["id"], "pick": "b"})
        ra, rb = recv(a, "duo"), recv(b, "duo")
        assert ra["state"] == rb["state"] == "reveal"
        assert (ra["you"], ra["partner"], ra["same"]) == ("a", "b", False)
        assert (rb["you"], rb["partner"], rb["same"]) == ("b", "a", False)
        # the card is closed now
        b.send_json({"type": "duo_pick", "id": card["id"], "pick": "a"})
        assert recv(b, "duo")["state"] == "expired"
        time.sleep(0.3)
        close(ca, cb)


def test_who_and_guess_are_seen_from_each_side(tmp_path):
    app, hub = make_web(tmp_path)
    with TestClient(app) as client:
        ca, a, cb, b, match_id = pair(client)
        who = start(a, b, "who")
        a.send_json({"type": "duo_pick", "id": who["id"], "pick": "me"})   # a: "me (a)"
        recv(a, "duo"), recv(b, "duo")
        b.send_json({"type": "duo_pick", "id": who["id"], "pick": "you"})  # b: "you (a)"
        ra, rb = recv(a, "duo"), recv(b, "duo")
        assert ra["same"] and rb["same"]
        assert (ra["you_think"], ra["partner_thinks"]) == ("you", "you")
        assert (rb["you_think"], rb["partner_thinks"]) == ("partner", "partner")

        guess = start(a, b, "guess")
        b.send_json({"type": "duo_pick", "id": guess["id"], "pick": "c"})  # the guess comes first
        recv(b, "duo"), recv(a, "duo")
        a.send_json({"type": "duo_pick", "id": guess["id"], "pick": "c"})  # the truth (a started)
        ra, rb = recv(a, "duo"), recv(b, "duo")
        assert ra["starter"] == "you" and rb["starter"] == "partner" and ra["same"] and rb["same"]
        time.sleep(0.3)
        close(ca, cb)


def test_cards_do_not_repeat_and_levels_hold(tmp_path):
    app, hub = make_web(tmp_path)
    with TestClient(app) as client:
        ca, a, cb, b, match_id = pair(client)
        seen = [start(a, b, "never")["value"] for _ in range(hub_mod.DUO_GAMES["never"])]
        assert sorted(seen) == list(range(1, hub_mod.DUO_GAMES["never"] + 1))
        for _ in range(4):
            card = start(a, b, "closer", level=3)
            assert card["level"] == 3 and 21 <= card["value"] <= 30
        assert 1 <= start(a, b, "closer", level=99)["level"] <= 1  # bad level -> level 1
        assert 1 <= start(a, b, "compliment")["value"] <= hub_mod.COMPLIMENTS
        time.sleep(0.3)
        close(ca, cb)


def test_unknown_cards_say_expired(tmp_path):
    app, hub = make_web(tmp_path)
    with TestClient(app) as client:
        ca, a, cb, b, match_id = pair(client)
        a.send_json({"type": "duo_pick", "id": 123456, "pick": "a"})
        assert recv(a, "duo") == {"type": "duo", "match_id": match_id, "id": 123456, "state": "expired"}
        a.send_json({"type": "wyr_vote", "id": 99, "pick": "a"})
        assert recv(a, "duo")["state"] == "expired"
        time.sleep(0.3)
        close(ca, cb)


def board(sock, limit=12):
    return recv(sock, "board", limit)


def test_tic_tac_toe_turns_and_win(tmp_path):
    app, hub = make_web(tmp_path)
    with TestClient(app) as client:
        ca, a, cb, b, match_id = pair(client)
        card = start(a, b, "ttt")
        gid = card["id"]
        b.send_json({"type": "board_move", "id": gid, "value": 4})  # not b's turn: ignored
        for who, sock, cell in ((a, a, 0), (b, b, 3), (a, a, 1), (b, b, 4)):
            sock.send_json({"type": "board_move", "id": gid, "value": cell})
            va, vb = board(a), board(b)
            assert va["cells"][cell] == ("you" if who is a else "partner") and vb["cells"][cell] == ("partner" if who is a else "you")
        a.send_json({"type": "board_move", "id": gid, "value": 3})  # taken: ignored
        a.send_json({"type": "board_move", "id": gid, "value": 2})
        va, vb = board(a), board(b)
        assert va["result"] == "win" and vb["result"] == "lose" and va["line"] == [0, 1, 2] and "turn" not in va
        a.send_json({"type": "board_move", "id": gid, "value": 5})
        assert board(a)["state"] == "expired"  # the game is over
        time.sleep(0.3)
        close(ca, cb)


def test_four_in_a_row_and_number_duel(tmp_path):
    app, hub = make_web(tmp_path)
    with TestClient(app) as client:
        ca, a, cb, b, match_id = pair(client)
        gid = start(a, b, "c4")["id"]
        for _ in range(3):
            a.send_json({"type": "board_move", "id": gid, "value": 0})
            board(a), board(b)
            b.send_json({"type": "board_move", "id": gid, "value": 1})
            board(a), board(b)
        a.send_json({"type": "board_move", "id": gid, "value": 0})
        va = board(a)
        board(b)
        assert va["result"] == "win" and len(va["line"]) == 4 and all(i % hub_mod.C4_COLS == 0 for i in va["line"])

        gid = start(a, b, "numduel")["id"]
        secret = hub._boards[gid]["secret"]
        wrong = 1 if secret != 1 else 2
        a.send_json({"type": "board_move", "id": gid, "value": wrong})
        va, vb = board(a), board(b)
        assert va["last"]["by"] == "you" and vb["last"]["by"] == "partner" and va["turn"] == "partner"
        assert (va["lo"], va["hi"]) == ((wrong + 1, 100) if secret > wrong else (1, wrong - 1))
        b.send_json({"type": "board_move", "id": gid, "value": secret})
        va, vb = board(a), board(b)
        assert vb["result"] == "win" and va["result"] == "lose" and va["secret"] == secret
        time.sleep(0.3)
        close(ca, cb)


def test_reaction_duel(tmp_path, monkeypatch):
    monkeypatch.setattr(hub_mod, "REACT_MIN_WAIT", 0.05)
    monkeypatch.setattr(hub_mod, "REACT_MAX_WAIT", 0.1)
    app, hub = make_web(tmp_path)
    with TestClient(app) as client:
        ca, a, cb, b, match_id = pair(client)
        # a false start loses
        gid = start(a, b, "react")["id"]
        a.send_json({"type": "board_move", "id": gid, "value": 0})
        va, vb = board(a), board(b)
        if va.get("reason") == "early":
            assert va["result"] == "lose" and vb["result"] == "win"
        else:  # GO came first on a slow machine: a was simply faster
            assert va["result"] == "win"
        # wait for GO, then the first tap wins
        gid = start(a, b, "react")["id"]
        assert board(a)["state"] == "go" and board(b)["state"] == "go"
        b.send_json({"type": "board_move", "id": gid, "value": 0})
        va, vb = board(a), board(b)
        assert vb["result"] == "win" and vb["reason"] == "fast" and va["result"] == "lose" and vb["ms"] >= 0
        time.sleep(0.3)
        close(ca, cb)


def test_quiz_reveals_the_right_answer(tmp_path):
    app, hub = make_web(tmp_path)
    with TestClient(app) as client:
        ca, a, cb, b, match_id = pair(client)
        card = start(a, b, "quiz")
        right = hub_mod.QUIZ_ANSWERS[card["value"] - 1]
        wrong = next(p for p in "abc" if p != right)
        a.send_json({"type": "duo_pick", "id": card["id"], "pick": right})
        recv(a, "duo"), recv(b, "duo")
        b.send_json({"type": "duo_pick", "id": card["id"], "pick": wrong})
        ra, rb = recv(a, "duo"), recv(b, "duo")
        assert ra["correct"] == rb["correct"] == right
        assert ra["you_right"] and not ra["partner_right"] and rb["partner_right"] and not rb["you_right"]
        emoji = start(a, b, "emoji")
        assert 1 <= emoji["value"] <= hub_mod.EMOJI_RIDDLES
        time.sleep(0.3)
        close(ca, cb)


def test_every_game_text_exists():
    for lang, d in LOCALES.items():
        for game, n in hub_mod.DUO_GAMES.items():
            for i in range(1, n + 1):
                assert d[f"app_{game}_{i}"], (lang, game, i)
                if game in ("match", "guess"):
                    for p in ("a", "b", "c"):
                        assert d[f"app_{game}_{i}_{p}"], (lang, game, i, p)
        for i in range(1, hub_mod.CLOSER_LEVELS * hub_mod.CLOSER_PER_LEVEL + 1):
            assert d[f"app_closer_{i}"]
        for i in range(1, hub_mod.COMPLIMENTS + 1):
            assert d[f"app_compliment_{i}"]
        for i in range(1, hub_mod.EMOJI_RIDDLES + 1):
            assert d[f"app_emoji_{i}"] and d[f"app_emoji_{i}_a"]
        for g in hub_mod.BOARD_GAMES:
            assert d[f"app_game_{g}"] and d[f"app_game_{g}_sub"]
        for lv in range(1, hub_mod.CLOSER_LEVELS + 1):
            assert d[f"app_closer_level_{lv}"] and d[f"app_closer_level_{lv}_sub"]
    # the app knows the same answer options as the server
    src = (ROOT / "app/webapp/static/games.js").read_text(encoding="utf-8")
    for game, picks in hub_mod.DUO_PICKS.items():
        m = re.search(game + r": \{ emoji: '[^']+', picks: \[([^\]]+)\] \}", src)
        assert m, game
        assert tuple(re.findall(r"'(\w+)'", m.group(1))) == picks
    used = {k for k in re.findall(r"S\('(app_[a-z0-9_]+)'", src) if not k.endswith("_")}
    for lang, d in LOCALES.items():
        assert not [k for k in used if k not in d], lang
