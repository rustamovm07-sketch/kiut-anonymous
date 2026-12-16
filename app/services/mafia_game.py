"""v24 Mafia: the rules, without any I/O (the engine in mafia_service runs timers, the database,
messages; everything here is plain data so it can be tested move by move).

Roles (v24.2: as rich as the big Telegram mafia bots, plus some)
  don       - the head of the mafia: their night choice is the mafia's kill (mafia team)
  mafia     - picks a victim with the Don; without a Don the mafia's majority decides
  doctor    - saves one person a night; never the same person two nights in a row     (5+ players)
  detective - checks one person a night and learns their exact role in the morning
  lover     - "Ma'shuqa": visits one person a night - that person's own night move is
              cancelled; never the same person two nights in a row                    (7+ players)
  maniac    - plays alone: kills one person a night; wins when only one other is left (8+ players)
  suicide   - "Suitsid": wins alone if the town votes them out (the game goes on)    (10+ players)
  civilian  - no night move; finds the mafia in the day talk and the vote

A night ends when every living night role has acted (or the time is up). The lover's visit is
applied first, then the kills (the doctor's patient survives), then the detective's answer. The
morning tells who died and what their role was. The day vote sends out the one person with most
votes, only if they have more votes than anyone else and more than the "skip" votes.

Town wins when no mafia and no maniac are left; the maniac wins when only one other person is
left; the mafia wins when they are at least as many as everyone else. After MAX_ROUNDS: a draw.
"""

from __future__ import annotations

import random
import time
from dataclasses import dataclass, field

MIN_PLAYERS = 4
MAX_PLAYERS = 30
MAX_ROUNDS = 12

LOBBY, NIGHT, DAY, VOTE, END = "lobby", "night", "day", "vote", "end"
PHASES = (LOBBY, NIGHT, DAY, VOTE, END)
MAFIA_TEAM = ("don", "mafia")
NIGHT_ROLES = ("don", "mafia", "doctor", "detective", "lover", "maniac")
ROLES = ("don", "mafia", "doctor", "detective", "lover", "maniac", "suicide", "civilian")
# what a night role does (the app / the bot show the matching prompt)
ACTION_OF = {"don": "kill", "mafia": "kill", "doctor": "heal", "detective": "check", "lover": "visit", "maniac": "maniac"}
TOWN, MAFIA, MANIAC, DRAW = "town", "mafia", "maniac", "draw"
SKIP = 0  # a vote for nobody


class MafiaError(Exception):
    """A move that is not allowed (the code is shown to the player as app_err_<code>)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def team_of(role: str) -> str:
    if role in MAFIA_TEAM:
        return MAFIA
    if role == "maniac":
        return MANIAC
    return TOWN


def mafia_count(n: int) -> int:
    if n <= 5:
        return 1
    if n <= 8:
        return 2
    if n <= 12:
        return 3
    return n // 4


def role_plan(n: int) -> list[str]:
    """The roles for n players (not shuffled)."""
    if n < MIN_PLAYERS:
        raise MafiaError("mafia_few_players")
    roles = ["don"] + ["mafia"] * (mafia_count(n) - 1) + ["detective"]
    if n >= 5:
        roles.append("doctor")
    if n >= 7:
        roles.append("lover")
    if n >= 8:
        roles.append("maniac")
    if n >= 10:
        roles.append("suicide")
    return roles + ["civilian"] * (n - len(roles))


@dataclass
class Player:
    uid: int
    seat: int
    name: str = ""
    role: str = ""
    alive: bool = True
    kicked: bool = False
    solo_win: bool = False  # the suicide who was voted out

    @property
    def team(self) -> str:
        return team_of(self.role)


@dataclass
class Game:
    players: list[Player]
    phase: str = LOBBY
    round: int = 0
    # this night: mafia picks {uid: seat}, the other night roles' seats
    kills: dict[int, int] = field(default_factory=dict)
    heal: int | None = None
    check: int | None = None
    visit: int | None = None  # the lover's
    maniac_kill: int | None = None
    last_heal: int | None = None  # the doctor's choice of the night before
    last_visit: int | None = None  # the lover's choice of the night before
    votes: dict[int, int] = field(default_factory=dict)  # uid -> seat (SKIP = nobody)
    checks: list[tuple[int, int, str]] = field(default_factory=list)  # (round, seat, role) - the detective's answers
    events: list[dict] = field(default_factory=list)  # public: everyone sees them
    notes: list[dict] = field(default_factory=list)  # private: {"uid", "k", ...} for one player
    winner: str | None = None

    # ------------------------------------------------------------------ lookups

    def by_uid(self, uid: int) -> Player | None:
        return next((p for p in self.players if p.uid == uid), None)

    def by_seat(self, seat: int) -> Player | None:
        return next((p for p in self.players if p.seat == seat), None)

    def alive(self) -> list[Player]:
        return [p for p in self.players if p.alive]

    def alive_with(self, *roles: str) -> list[Player]:
        return [p for p in self.players if p.alive and p.role in roles]

    def _event(self, kind: str, **data) -> dict:
        event = {"k": kind, "round": self.round, "ts": int(time.time() * 1000), **data}
        self.events.append(event)
        return event

    def _note(self, uid: int, kind: str, **data) -> None:
        self.notes.append({"uid": uid, "k": kind, "round": self.round, **data})

    def _death(self, kind: str, p: Player, **extra) -> dict:
        p.alive = False
        return self._event(kind, seat=p.seat, name=p.name, role=p.role, **extra)

    # ------------------------------------------------------------------ start

    def deal(self, rng: random.Random | None = None) -> None:
        rng = rng or random.Random()
        if len(self.players) < MIN_PLAYERS:
            raise MafiaError("mafia_few_players")
        roles = role_plan(len(self.players))
        rng.shuffle(roles)
        seats = list(range(1, len(self.players) + 1))
        rng.shuffle(self.players)
        for p, role, seat in zip(self.players, roles, seats):
            p.role, p.seat, p.alive = role, seat, True
        self.players.sort(key=lambda p: p.seat)
        specials = sorted({p.role for p in self.players if p.role not in ("civilian", "mafia")})
        self._event("start", n=len(self.players), mafia=len(self.alive_with(*MAFIA_TEAM)), roles=specials)
        self.start_night()

    # ------------------------------------------------------------------ night

    def start_night(self) -> None:
        self.round += 1
        self.phase = NIGHT
        self.kills, self.heal, self.check, self.visit, self.maniac_kill = {}, None, None, None, None
        self._event("night")

    def _target(self, seat: object, *, not_self: Player | None = None) -> Player:
        if not isinstance(seat, int) or isinstance(seat, bool):
            raise MafiaError("invalid")
        target = self.by_seat(seat)
        if target is None or not target.alive:
            raise MafiaError("mafia_bad_target")
        if not_self is not None and target.uid == not_self.uid:
            raise MafiaError("mafia_bad_target")
        return target

    def act(self, uid: int, seat: object) -> dict:
        """A night move (can be changed until the night ends; a check cannot)."""
        if self.phase != NIGHT:
            raise MafiaError("mafia_not_now")
        me = self.by_uid(uid)
        if me is None or not me.alive:
            raise MafiaError("mafia_not_playing")
        if me.role in MAFIA_TEAM:
            target = self._target(seat)
            if target.team == MAFIA:
                raise MafiaError("mafia_bad_target")
            self.kills[uid] = target.seat
            return {"kill": target.seat}
        if me.role == "doctor":
            target = self._target(seat)
            if target.seat == self.last_heal:
                raise MafiaError("mafia_heal_twice")
            self.heal = target.seat
            return {"heal": target.seat}
        if me.role == "detective":
            if self.check is not None:
                raise MafiaError("mafia_checked")
            target = self._target(seat, not_self=me)
            self.check = target.seat
            return {"check": target.seat}  # the answer comes in the morning (the lover may stop it)
        if me.role == "lover":
            target = self._target(seat, not_self=me)
            if target.seat == self.last_visit:
                raise MafiaError("mafia_visit_twice")
            self.visit = target.seat
            return {"visit": target.seat}
        if me.role == "maniac":
            target = self._target(seat, not_self=me)
            self.maniac_kill = target.seat
            return {"maniac": target.seat}
        raise MafiaError("mafia_no_action")

    def acted(self, p: Player) -> bool:
        if p.role in MAFIA_TEAM:
            return p.uid in self.kills
        return {"doctor": self.heal, "detective": self.check, "lover": self.visit, "maniac": self.maniac_kill}.get(p.role) is not None

    def night_done(self) -> bool:
        """Every living night role has acted (the Don's choice is enough for the mafia)."""
        don = self.alive_with("don")
        mafia = self.alive_with(*MAFIA_TEAM)
        mafia_done = don[0].uid in self.kills if don else all(p.uid in self.kills for p in mafia)
        others = self.alive_with("doctor", "detective", "lover", "maniac")
        return mafia_done and all(self.acted(p) for p in others)

    def mafia_choice(self, rng: random.Random | None = None, blocked: set[int] | None = None) -> int | None:
        """The victim: the Don's pick; without a Don (or when the lover kept the Don busy) the
        mafia's most named seat (ties: random)."""
        blocked = blocked or set()
        don = self.alive_with("don")
        if don and don[0].uid in self.kills and don[0].uid not in blocked:
            return self.kills[don[0].uid]
        picks = [seat for uid, seat in self.kills.items()
                 if uid not in blocked and (p := self.by_uid(uid)) is not None and p.alive]
        if not picks:
            return None
        counts: dict[int, int] = {}
        for seat in picks:
            counts[seat] = counts.get(seat, 0) + 1
        best = max(counts.values())
        return (rng or random).choice(sorted(s for s, c in counts.items() if c == best))

    def end_night(self, rng: random.Random | None = None) -> None:
        """Morning: the lover's visit cancels a move, the kills happen unless the doctor saved the
        person, the detective learns a role; then the day talk (or the end)."""
        if self.phase != NIGHT:
            raise MafiaError("mafia_not_now")
        blocked: set[int] = set()
        guest = self.by_seat(self.visit) if self.visit is not None else None
        if guest is not None and guest.alive:
            blocked.add(guest.uid)
            if self.acted(guest) or guest.role in NIGHT_ROLES:
                self._note(guest.uid, "blocked")
        heal = self.heal if not any(p.uid in blocked for p in self.alive_with("doctor")) else None
        deaths: list[tuple[Player, str]] = []
        saved = False
        victim_seat = self.mafia_choice(rng, blocked)
        victim = self.by_seat(victim_seat) if victim_seat is not None else None
        if victim is not None and victim.alive:
            if victim.seat == heal:
                saved = True
            else:
                deaths.append((victim, "mafia"))
        maniac = self.alive_with("maniac")
        if maniac and maniac[0].uid not in blocked and self.maniac_kill is not None:
            target = self.by_seat(self.maniac_kill)
            if target is not None and target.alive and all(target is not d for d, _ in deaths):
                if target.seat == heal:
                    saved = True
                else:
                    deaths.append((target, "maniac"))
        for detective in self.alive_with("detective"):
            if detective.uid not in blocked and self.check is not None:
                target = self.by_seat(self.check)
                if target is not None:
                    self.checks.append((self.round, target.seat, target.role))
                    self._note(detective.uid, "check", seat=target.seat, name=target.name, role=target.role)
        for p, by in deaths:
            self._death("kill", p, by=by)
        if saved:
            self._event("saved")
        if not deaths and not saved:
            self._event("quiet")
        self.last_heal = self.heal
        self.last_visit = self.visit
        if not self._check_end():
            self.phase = DAY
            self._event("day")

    # ------------------------------------------------------------------ day

    def start_vote(self) -> None:
        if self.phase != DAY:
            raise MafiaError("mafia_not_now")
        self.phase = VOTE
        self.votes = {}
        self._event("vote")

    def vote(self, uid: int, seat: object) -> None:
        if self.phase != VOTE:
            raise MafiaError("mafia_not_now")
        me = self.by_uid(uid)
        if me is None or not me.alive:
            raise MafiaError("mafia_not_playing")
        if seat == SKIP:
            self.votes[uid] = SKIP
            return
        target = self._target(seat, not_self=me)
        self.votes[uid] = target.seat

    def votes_done(self) -> bool:
        return all(p.uid in self.votes for p in self.alive())

    def tally(self) -> dict[int, int]:
        """seat -> votes (only votes of living players count; SKIP included)."""
        counts: dict[int, int] = {}
        for uid, seat in self.votes.items():
            voter = self.by_uid(uid)
            if voter is None or not voter.alive:
                continue
            counts[seat] = counts.get(seat, 0) + 1
        return counts

    def end_vote(self) -> None:
        if self.phase != VOTE:
            raise MafiaError("mafia_not_now")
        counts = self.tally()
        skips = counts.pop(SKIP, 0)
        out = None
        if counts:
            best = max(counts.values())
            leaders = [s for s, c in counts.items() if c == best]
            if len(leaders) == 1 and best > skips:
                out = self.by_seat(leaders[0])
        if out is not None and out.alive:
            self._death("lynch", out, votes=counts.get(out.seat, 0))
            if out.role == "suicide":
                out.solo_win = True  # the suicide wanted exactly this
                self._event("suicide_win", seat=out.seat, name=out.name)
        else:
            self._event("no_lynch")
        self.votes = {}
        if not self._check_end():
            if self.round >= MAX_ROUNDS:
                self._finish(DRAW)
            else:
                self.start_night()

    # ------------------------------------------------------------------ host

    def kick(self, seat: int) -> None:
        """Taken out (left the game, broke the rules): they die, the role is shown."""
        p = self.by_seat(seat)
        if p is None or not p.alive:
            raise MafiaError("mafia_bad_target")
        p.kicked = True
        self._death("kicked", p)
        self.kills = {uid: s for uid, s in self.kills.items() if uid != p.uid and s != seat}
        self.votes = {uid: s for uid, s in self.votes.items() if uid != p.uid and s != seat}
        for attr in ("heal", "visit", "maniac_kill", "check"):
            if getattr(self, attr) == seat:
                setattr(self, attr, None)
        self._check_end()

    def advance(self, rng: random.Random | None = None) -> None:
        """The phase is over (time is up / everyone acted / the host skipped it)."""
        if self.phase == NIGHT:
            self.end_night(rng)
        elif self.phase == DAY:
            self.start_vote()
        elif self.phase == VOTE:
            self.end_vote()

    # ------------------------------------------------------------------ end

    def _check_end(self) -> bool:
        if self.phase == END:
            return True
        mafia = len(self.alive_with(*MAFIA_TEAM))
        maniac = len(self.alive_with("maniac"))
        town = len(self.alive()) - mafia - maniac
        if mafia == 0 and maniac == 0:
            self._finish(TOWN)
        elif mafia == 0 and maniac and town <= 1:
            self._finish(MANIAC)
        elif mafia and mafia >= town + maniac:
            self._finish(MAFIA)
        return self.phase == END

    def _finish(self, winner: str) -> None:
        self.phase = END
        self.winner = winner
        self._event("end", winner=winner)

    def winners(self) -> list[Player]:
        out = []
        for p in self.players:
            if p.kicked:
                continue
            if p.solo_win:
                out.append(p)
            elif self.winner == TOWN and p.team == TOWN and p.role != "suicide":
                out.append(p)
            elif self.winner in (MAFIA, MANIAC) and p.team == self.winner:
                out.append(p)
        return out
