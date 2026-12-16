"""v24 Mafia in Telegram groups: what the bot shows (the engine is app.services.mafia_service).

In the group: the registration message (join / leave, admins: start / cancel), the night and
morning news, the day talk (people simply write in the group), the vote message with a button
per living player. In private: the role, and every night the buttons of the night move.

The owner's rule: when the game ends (or is cancelled) the bot deletes every message it sent
for the game - in the group and in private - and leaves only the final "who won" message.
Edits of the registration / vote message are throttled (Telegram limits edits in groups).
"""

from __future__ import annotations

import asyncio
import contextlib
import html
import logging
import time

from aiogram import Bot
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from app.bot.keyboards.callbacks import MafiaCB
from app.localization import t
from app.services import mafia_game as rules
from app.services.mafia_game import NIGHT, VOTE

logger = logging.getLogger(__name__)

EDIT_GAP = 2.5  # seconds between two edits of the same message
ROLE_EMOJI = {"civilian": "👨‍💼", "mafia": "🤵", "don": "🎩", "doctor": "👨‍⚕️", "detective": "🕵️", "lover": "💃",
              "maniac": "🔪", "suicide": "🤡"}


def esc(text: str) -> str:
    return html.escape(text or "")


class GroupFront:
    def __init__(self, engine, bot: Bot, chat_id: int, lang: str, bot_username: str = "") -> None:
        self.engine = engine
        self.bot = bot
        self.chat_id = chat_id
        self.lang = lang
        self.bot_username = bot_username
        self.tg: dict[int, int] = {}  # player user id -> Telegram id (private messages)
        self.langs: dict[int, str] = {}
        self.sent: list[tuple[int, int]] = []  # (chat id, message id) to delete at the end
        self.reg_id: int | None = None
        self.vote_id: int | None = None
        self.prompts: dict[int, tuple[int, int]] = {}  # user id -> their night buttons message
        self._timers: dict[str, asyncio.Task] = {}

    # ------------------------------------------------------------------ helpers

    def register(self, user_id: int, telegram_id: int, lang: str | None) -> None:
        self.tg[user_id] = telegram_id
        self.langs[user_id] = lang or self.lang

    def name(self, p) -> str:
        return esc(p.name) if p.name else t(self.lang, "mafia_g_player", n=p.seat)

    async def _send(self, chat_id: int, text: str, markup=None, keep: bool = False):
        try:
            msg = await self.bot.send_message(chat_id, text, reply_markup=markup, disable_web_page_preview=True)
        except Exception as exc:
            logger.warning("mafia: send to %s failed: %s", chat_id, exc)
            return None
        if not keep:
            self.sent.append((chat_id, msg.message_id))
        return msg

    async def _edit(self, chat_id: int, message_id: int | None, text: str, markup=None) -> None:
        if message_id is None:
            return
        try:
            await self.bot.edit_message_text(text=text, chat_id=chat_id, message_id=message_id, reply_markup=markup,
                                             disable_web_page_preview=True)
        except Exception as exc:  # "message is not modified" and friends
            logger.debug("mafia: edit failed: %s", exc)

    def _soon(self, key: str, make) -> None:
        """Run make() in EDIT_GAP seconds unless it is already waiting (many joins -> one edit)."""
        task = self._timers.get(key)
        if task is not None and not task.done():
            return

        async def later():
            await asyncio.sleep(EDIT_GAP)
            await make()

        self._timers[key] = asyncio.create_task(later())

    def _stop_timers(self) -> None:
        for task in self._timers.values():
            task.cancel()
        self._timers.clear()

    async def hello(self, telegram_id: int, lang: str) -> bool:
        """Can the bot write to this person in private? (roles and night moves come there)"""
        msg = await self._send(telegram_id, t(lang, "mafia_g_joined_dm"))
        return msg is not None

    # ------------------------------------------------------------------ registration

    def _reg_text(self, room) -> str:
        players = room.game.players
        lines = [t(self.lang, "mafia_g_reg_title"), "",
                 t(self.lang, "mafia_g_reg_rules", min=rules.MIN_PLAYERS, sec=room.cfg.get("auto_start", 90))]
        lines.append("")
        lines.append(t(self.lang, "mafia_g_reg_count", n=len(players), max=room.cfg["max_players"]))
        lines += [f"{p.seat}. {self.name(p)}" for p in players]
        if room.status == "lobby" and room.ends_at:
            # the bot is the host: the game starts by itself
            lines += ["", t(self.lang, "mafia_g_starts_in", sec=max(0, int(room.ends_at - time.time())))]
        return "\n".join(lines)

    def _reg_markup(self, room) -> InlineKeyboardMarkup:
        g = room.game_id
        rows = [
            [InlineKeyboardButton(text=t(self.lang, "mafia_g_btn_join"), callback_data=MafiaCB(action="j", game=g).pack()),
             InlineKeyboardButton(text=t(self.lang, "mafia_g_btn_leave"), callback_data=MafiaCB(action="l", game=g).pack())],
            [InlineKeyboardButton(text=t(self.lang, "mafia_g_btn_start"), callback_data=MafiaCB(action="s", game=g).pack()),
             InlineKeyboardButton(text=t(self.lang, "mafia_g_btn_cancel"), callback_data=MafiaCB(action="c", game=g).pack())],
        ]
        if self.bot_username:
            rows.append([InlineKeyboardButton(text=t(self.lang, "mafia_g_btn_bot"), url=f"https://t.me/{self.bot_username}?start=grp")])
        return InlineKeyboardMarkup(inline_keyboard=rows)

    async def opened(self, room) -> None:
        msg = await self._send(self.chat_id, self._reg_text(room), self._reg_markup(room))
        self.reg_id = msg.message_id if msg is not None else None

    async def repost(self, room) -> None:
        """/mafia again while the registration is open: the message comes down to the bottom."""
        if room.status != "lobby":
            await self._send(self.chat_id, t(self.lang, "mafia_g_running"))
            return
        old = self.reg_id
        await self.opened(room)
        if old is not None:
            with contextlib.suppress(Exception):
                await self.bot.delete_message(self.chat_id, old)

    async def changed(self, room) -> None:
        if room.status == "lobby":
            self._soon("reg", lambda: self._edit(self.chat_id, self.reg_id, self._reg_text(room), self._reg_markup(room)))
        elif room.status == "running" and room.game.phase == VOTE and self.vote_id is not None:
            vote_id = self.vote_id
            self._soon("vote", lambda: self._edit(self.chat_id, vote_id, self._vote_text(room), self._vote_markup(room))
                       if self.vote_id == vote_id and room.game.phase == VOTE else asyncio.sleep(0))

    # ------------------------------------------------------------------ the game

    async def started(self, room) -> None:
        self._stop_timers()
        await self._edit(self.chat_id, self.reg_id, self._reg_text(room) + "\n\n" + t(self.lang, "mafia_g_started"))
        game = room.game
        team = [p for p in game.players if p.team == rules.MAFIA]
        for p in game.players:
            tg = self.tg.get(p.uid)
            if tg is None:
                continue
            lang = self.langs.get(p.uid, self.lang)
            text = t(lang, "mafia_g_role", emoji=ROLE_EMOJI.get(p.role, "🎭"), role=t(lang, f"mafia_role_{p.role}"),
                     hint=t(lang, f"mafia_hint_{p.role}"))
            if p.team == rules.MAFIA and len(team) > 1:
                mates = ", ".join(f"{self.name(m)} ({t(lang, 'mafia_role_' + m.role)})" for m in team if m.uid != p.uid)
                text += "\n\n" + t(lang, "mafia_g_team", names=mates) + "\n" + t(lang, "mafia_g_team_chat")
            await self._send(tg, text)

    def _bot_button(self) -> InlineKeyboardMarkup | None:
        if not self.bot_username:
            return None
        return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(
            text=t(self.lang, "mafia_g_btn_to_bot"), url=f"https://t.me/{self.bot_username}")]])

    def _event_line(self, room, e: dict) -> str | None:
        lang = self.lang
        who = esc(e.get("name") or "") or t(lang, "mafia_g_player", n=e.get("seat", 0))
        role = t(lang, f"mafia_role_{e['role']}") if e.get("role") else ""
        k = e["k"]
        if k == "start":
            line = t(lang, "mafia_ev_start", n=e["n"], mafia=e["mafia"])
            if e.get("roles"):
                roles = ", ".join(f"{ROLE_EMOJI.get(r, '')} {t(lang, 'mafia_role_' + r)}" for r in e["roles"])
                line += "\n" + t(lang, "mafia_g_roles_in_game", roles=roles)
            return line
        if k == "night":
            return t(lang, "mafia_g_night", round=e["round"], sec=room.cfg["night"])
        if k == "kill":
            return t(lang, "mafia_ev_kill_maniac" if e.get("by") == "maniac" else "mafia_ev_kill", name=who, role=role)
        if k == "suicide_win":
            return t(lang, "mafia_ev_suicide_win", name=who)
        if k == "saved":
            return t(lang, "mafia_ev_saved")
        if k == "quiet":
            return t(lang, "mafia_ev_quiet")
        if k == "day":
            alive = ", ".join(self.name(p) for p in room.game.alive())
            return t(lang, "mafia_g_day", round=e["round"], sec=room.cfg["day"], alive=alive)
        if k == "lynch":
            return t(lang, "mafia_ev_lynch", name=who, role=role)
        if k == "no_lynch":
            return t(lang, "mafia_ev_no_lynch")
        if k == "kicked":
            return t(lang, "mafia_ev_kicked", name=who, role=role)
        return None  # "vote" has its own message, "end" the final one

    async def events(self, room, events: list[dict]) -> None:
        lines = [line for e in events if (line := self._event_line(room, e))]
        kinds = {e["k"] for e in events}
        if lines:
            # the night message carries "go to the bot": night moves are made in private
            markup = self._bot_button() if "night" in kinds else None
            await self._send(self.chat_id, "\n\n".join(lines), markup)
        if "vote" in kinds and room.game.phase == VOTE:
            msg = await self._send(self.chat_id, self._vote_text(room), self._vote_markup(room))
            self.vote_id = msg.message_id if msg is not None else None
        if "night" in kinds and room.game.phase == NIGHT:
            await self._night_prompts(room)
        # v24.2: who just died may say one last thing (they write it to the bot)
        if room.game.phase != rules.END:
            for e in events:
                if e["k"] in ("kill", "lynch"):
                    p = room.game.by_seat(e.get("seat"))
                    tg = self.tg.get(p.uid) if p is not None else None
                    if tg is not None:
                        await self._send(tg, t(self.langs.get(p.uid, self.lang), "mafia_g_last_word_dm"))

    async def notes(self, room, notes: list[dict]) -> None:
        """Private news: the detective's answer, "the lover kept you busy tonight"."""
        for n in notes:
            tg = self.tg.get(n["uid"])
            if tg is None:
                continue
            lang = self.langs.get(n["uid"], self.lang)
            if n["k"] == "check":
                target = room.game.by_seat(n["seat"])
                name = self.name(target) if target is not None else "—"
                await self._send(tg, t(lang, "mafia_g_check_result", name=name, emoji=ROLE_EMOJI.get(n["role"], ""),
                                       role=t(lang, f"mafia_role_{n['role']}")))
            elif n["k"] == "blocked":
                await self._send(tg, t(lang, "mafia_g_blocked"))

    async def last_word(self, room, seat: int, name: str, text: str) -> None:
        who = esc(name) or t(self.lang, "mafia_g_player", n=seat)
        await self._send(self.chat_id, t(self.lang, "mafia_g_last_word", name=who, text=esc(text)))

    async def mafia_chat(self, room, user_id: int, text: str) -> None:
        """A mafia member wrote to the bot at night: their team mates get it."""
        me = room.game.by_uid(user_id)
        if me is None:
            return
        for mate in room.game.alive_with(*rules.MAFIA_TEAM):
            tg = self.tg.get(mate.uid)
            if mate.uid != user_id and tg is not None:
                await self._send(tg, t(self.langs.get(mate.uid, self.lang), "mafia_g_mafia_chat", name=self.name(me), text=esc(text)))

    # ------------------------------------------------------------------ night

    def _targets(self, room, p) -> list:
        game = room.game
        if p.role in rules.MAFIA_TEAM:
            return [x for x in game.alive() if x.team != rules.MAFIA]
        if p.role == "doctor":
            return [x for x in game.alive() if x.seat != game.last_heal]
        if p.role == "detective":
            return [x for x in game.alive() if x.uid != p.uid]
        if p.role == "lover":
            return [x for x in game.alive() if x.uid != p.uid and x.seat != game.last_visit]
        if p.role == "maniac":
            return [x for x in game.alive() if x.uid != p.uid]
        return []

    async def _night_prompts(self, room) -> None:
        self.prompts = {}
        for p in room.game.alive_with(*rules.NIGHT_ROLES):
            tg = self.tg.get(p.uid)
            if tg is None:
                continue
            lang = self.langs.get(p.uid, self.lang)
            buttons = [InlineKeyboardButton(text=f"{x.seat}. {x.name or t(lang, 'mafia_g_player', n=x.seat)}"[:60],
                                            callback_data=MafiaCB(action="a", game=room.game_id, seat=x.seat).pack())
                       for x in self._targets(room, p)]
            rows = [buttons[i:i + 2] for i in range(0, len(buttons), 2)]
            kind = rules.ACTION_OF[p.role]
            msg = await self._send(tg, t(lang, f"mafia_g_prompt_{kind}", round=room.game.round, sec=room.cfg["night"]),
                                   InlineKeyboardMarkup(inline_keyboard=rows))
            if msg is not None:
                self.prompts[p.uid] = (tg, msg.message_id)

    async def acted(self, room, user_id: int, result: dict) -> None:
        game = room.game
        me = game.by_uid(user_id)
        if me is None:
            return
        lang = self.langs.get(user_id, self.lang)
        seat = next((result[k] for k in ("kill", "heal", "check", "visit", "maniac") if result.get(k)), None)
        target = game.by_seat(seat) if seat else None
        tname = self.name(target) if target is not None else "—"
        # the detective's answer comes in the morning (the lover may stop it)
        text = t(lang, "mafia_g_check_wait" if "check" in result else "mafia_g_chosen", name=tname)
        prompt = self.prompts.get(user_id)
        if prompt is not None and "check" in result:
            await self._edit(prompt[0], prompt[1], text)  # a check cannot be changed: buttons go away
        elif prompt is not None:
            await self._send(prompt[0], text)
        if "kill" in result:
            for mate in game.alive_with(*rules.MAFIA_TEAM):
                tg = self.tg.get(mate.uid)
                if mate.uid != user_id and tg is not None:
                    await self._send(tg, t(self.langs.get(mate.uid, self.lang), "mafia_g_mate_pick",
                                           who=self.name(me), name=tname))

    # ------------------------------------------------------------------ vote

    def _vote_text(self, room) -> str:
        game = room.game
        lines = [t(self.lang, "mafia_g_vote", sec=room.cfg["vote"]), ""]
        by_target: dict[int, list[str]] = {}
        for uid, seat in game.votes.items():
            voter = game.by_uid(uid)
            if voter is not None and voter.alive:
                by_target.setdefault(seat, []).append(self.name(voter))
        for p in game.alive():
            voters = by_target.get(p.seat, [])
            lines.append(f"{p.seat}. {self.name(p)} — {len(voters)}" + (f" ({', '.join(voters)})" if voters else ""))
        skips = by_target.get(rules.SKIP, [])
        lines.append(t(self.lang, "mafia_g_vote_skip", n=len(skips)))
        return "\n".join(lines)

    def _vote_markup(self, room) -> InlineKeyboardMarkup:
        g = room.game_id
        buttons = [InlineKeyboardButton(text=f"{p.seat}. {p.name or t(self.lang, 'mafia_g_player', n=p.seat)}"[:60],
                                        callback_data=MafiaCB(action="v", game=g, seat=p.seat).pack())
                   for p in room.game.alive()]
        rows = [buttons[i:i + 2] for i in range(0, len(buttons), 2)]
        rows.append([InlineKeyboardButton(text=t(self.lang, "mafia_g_btn_skip"),
                                          callback_data=MafiaCB(action="v", game=g, seat=rules.SKIP).pack())])
        return InlineKeyboardMarkup(inline_keyboard=rows)

    # ------------------------------------------------------------------ the end

    async def _clean(self) -> None:
        """Delete every message the bot sent for this game (group + private)."""
        self._stop_timers()
        for chat_id, message_id in self.sent:
            with contextlib.suppress(Exception):
                await self.bot.delete_message(chat_id, message_id)
            await asyncio.sleep(0.05)
        self.sent.clear()
        self.prompts.clear()
        self.reg_id = self.vote_id = None

    async def finished(self, room, result: dict) -> None:
        await self._clean()
        lang = self.lang
        winner = result.get("winner")
        rows = []
        for w in result["winners"]:
            name = esc(w["name"]) or t(lang, "mafia_g_player", n=w["seat"])
            role = f"{ROLE_EMOJI.get(w.get('role') or '', '🏆')} {t(lang, 'mafia_role_' + w['role'])}" if w.get("role") else "🏆"
            pay = result["paid"].get(w["uid"])
            rows.append(f"{role} — <b>{name}</b>" + (f" (+{pay['points']})" if pay and pay.get("points") else "")
                        + (" · " + t(lang, "mafia_g_solo") if w.get("solo") else ""))
        if winner in (rules.TOWN, rules.MAFIA, rules.MANIAC):
            text = t(lang, "mafia_g_end", side=t(lang, f"mafia_side_{winner}"), names="\n".join(rows) or "—")
        else:
            text = t(lang, "mafia_g_end_draw") + ("\n\n" + "\n".join(rows) if rows else "")
        text += "\n\n" + t(lang, "mafia_g_end_more")
        await self._send(self.chat_id, text, keep=True)

    async def cancelled(self, room) -> None:
        await self._clean()
        msg = await self._send(self.chat_id, t(self.lang, "mafia_g_cancelled"), keep=True)
        if msg is not None:
            async def drop():
                await asyncio.sleep(60)
                with contextlib.suppress(Exception):
                    await self.bot.delete_message(self.chat_id, msg.message_id)

            self._timers["drop"] = asyncio.create_task(drop())
