"""v24 Mafia: the rules, without any I/O (the engine in mafia_service runs timers, the database,
messages; everything here is plain data so it can be tested move by move).

Roles
  don       - the head of the mafia: their night choice is the kill (mafia team)
  mafia     - picks a victim at night with the Don; if the Don is dead, the mafia's majority decides
  doctor    - saves one person a night; never the same person two nights in a row
  detective - checks one person a night: mafia or not (the Don is found as mafia too)
  civilian  - no night action; finds the mafia in the day talk and the vote

A night ends when every living night role has acted (or the time is up). The morning tells who
died and what their role was. The day vote sends out the one person with most votes, only if
they have more votes than anyone else and more than the "skip" votes. Town wins when no mafia is
left; mafia wins when they are at least as many as everyone else. After MAX_ROUNDS the game ends
in a draw (two careful sides could otherwise play for ever).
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
NIGHT_ROLES = ("don", "mafia", "doctor", "detective")
TOWN, MAFIA, DRAW = "town", "mafia", "draw"
SKIP = 0  # a vote for nobody


class MafiaError(Exception):
    """A move that is not allowed (the code is shown to the player as app_err_<code>)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def team_of(role: str) -> str:
    return MAFIA if role in MAFIA_TEAM else TOWN


def mafia_count(n: int) -> int:
    if n <= 5:
        return 1
    if n <= 8:
        return 2
    if n <= 12:
        return 3
    return n // 4


def role_plan(n: int) -> list[str]:
    """The roles for n players (not shuffled): the Don, the other mafia, the detective, from 5
    players a doctor, the rest civilians."""
    if n < MIN_PLAYERS:
        raise MafiaError("mafia_few_players")
    roles = ["don"] + ["mafia"] * (mafia_count(n) - 1) + ["detective"]
    if n >= 5:
        roles.append("doctor")
    return roles + ["civilian"] * (n - len(roles))


@dataclass
class Player:
    uid: int
    seat: int
    name: str = ""
    role: str = ""
    alive: bool = True
    kicked: bool = False

    @property
    def team(self) -> str:
        return team_of(self.role)


@dataclass
class Game:
    players: list[Player]
    phase: str = LOBBY
    round: int = 0
    # this night: mafia picks {uid: seat}, the doctor's / detective's seat
    kills: dict[int, int] = field(default_factory=dict)
    heal: int | None = None
    check: int | None = None
    last_heal: int | None = None  # the doctor's choice of the night before
    votes: dict[int, int] = field(default_factory=dict)  # uid -> seat (SKIP = nobody)
    checks: list[tuple[int, int, bool]] = field(default_factory=list)  # (round, seat, is mafia)
    events: list[dict] = field(default_factory=list)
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

    def _death(self, kind: str, p: Player) -> dict:
        p.alive = False
        return self._event(kind, seat=p.seat, name=p.name, role=p.role)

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
        self._event("start", n=len(self.players), mafia=len(self.alive_with(*MAFIA_TEAM)))
        self.start_night()

    # ------------------------------------------------------------------ night

    def start_night(self) -> None:
        self.round += 1
        self.phase = NIGHT
        self.kills, self.heal, self.check = {}, None, None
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
        """A night move. Returns what the player learns (the detective's answer)."""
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
                raise MafiaError("mafia_checked")  # one check a night, and it cannot be taken back
            target = self._target(seat, not_self=me)
            self.check = target.seat
            found = target.team == MAFIA
            self.checks.append((self.round, target.seat, found))
            return {"check": target.seat, "mafia": found}
        raise MafiaError("mafia_no_action")

    def night_done(self) -> bool:
        """Every living night role has acted (the Don's choice is enough for the mafia)."""
        don = self.alive_with("don")
        mafia = self.alive_with(*MAFIA_TEAM)
        if don:
            mafia_done = don[0].uid in self.kills
        else:
            mafia_done = all(p.uid in self.kills for p in mafia)
        doctor_done = not self.alive_with("doctor") or self.heal is not None
        detective_done = not self.alive_with("detective") or self.check is not None
        return mafia_done and doctor_done and detective_done

    def mafia_choice(self, rng: random.Random | None = None) -> int | None:
        """The victim: the Don's pick; without a Don the mafia's most named seat (ties: random)."""
        don = self.alive_with("don")
        if don and don[0].uid in self.kills:
            return self.kills[don[0].uid]
        picks = [seat for uid, seat in self.kills.items() if (p := self.by_uid(uid)) is not None and p.alive]
        if not picks:
            return None
        counts: dict[int, int] = {}
        for seat in picks:
            counts[seat] = counts.get(seat, 0) + 1
        best = max(counts.values())
        return (rng or random).choice(sorted(s for s, c in counts.items() if c == best))

    def end_night(self, rng: random.Random | None = None) -> None:
        """Morning: the victim dies unless the doctor saved them; then the day talk (or the end)."""
        if self.phase != NIGHT:
            raise MafiaError("mafia_not_now")
        victim_seat = self.mafia_choice(rng)
        victim = self.by_seat(victim_seat) if victim_seat is not None else None
        if victim is not None and victim.alive and victim_seat != self.heal:
            self._death("kill", victim)
        elif victim is not None:
            self._event("saved")
        else:
            self._event("quiet")
        self.last_heal = self.heal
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
            self._death("lynch", out)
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
        """The host takes someone out (left the game, broke the rules): they die, role shown."""
        p = self.by_seat(seat)
        if p is None or not p.alive:
            raise MafiaError("mafia_bad_target")
        p.kicked = True
        self._death("kicked", p)
        self.kills = {uid: s for uid, s in self.kills.items() if uid != p.uid and s != seat}
        self.votes = {uid: s for uid, s in self.votes.items() if uid != p.uid and s != seat}
        if self.heal == seat:
            self.heal = None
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
        mafia = len(self.alive_with(*MAFIA_TEAM))
        town = len(self.alive()) - mafia
        if mafia == 0:
            self._finish(TOWN)
        elif mafia >= town:
            self._finish(MAFIA)
        return self.phase == END

    def _finish(self, winner: str) -> None:
        self.phase = END
        self.winner = winner
        self._event("end", winner=winner)

    def winners(self) -> list[Player]:
        if self.winner in (TOWN, MAFIA):
            return [p for p in self.players if p.team == self.winner and not p.kicked]
        return []
