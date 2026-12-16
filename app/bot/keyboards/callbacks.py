from aiogram.filters.callback_data import CallbackData


class AdminReportCB(CallbackData, prefix="ar"):
    report_id: int
    action: str  # 1d | 7d | perm | dismiss


class ModerationCB(CallbackData, prefix="mod"):
    target: str  # post | poll
    item_id: int
    approve: bool


class MafiaCB(CallbackData, prefix="mf"):
    """v24 Mafia in groups: j (join) | l (leave) | s (start) | c (cancel) | v (vote, seat 0 = nobody)
    in the group; a (night move) in private."""

    action: str
    game: int
    seat: int = 0


class AskCB(CallbackData, prefix="ak"):
    """v24.1 anonymous questions: mine | again (token) | cancel | reply / block / report (item = question id)."""

    action: str
    item: int = 0
    token: str = ""


class MenuCB(CallbackData, prefix="m"):
    """v7 bot menu: help | settings | contact | rules | privacy | home | lang:<code> | notif:<kind>."""

    action: str


class ContactCB(CallbackData, prefix="ct"):
    """v7 contact the team: chosen topic (or "cancel")."""

    kind: str


class SupportStaffCB(CallbackData, prefix="sup"):
    """v7 staff actions on a support message: a (answer) | c (close)."""

    action: str
    ticket_id: int


class InlinePollCB(CallbackData, prefix="ip"):
    """v8 vote in an anonymous poll sent with inline mode or /poll."""

    token: str
    option: int


class GroupAnonCB(CallbackData, prefix="ga"):
    """v8 anonymous group messages: accept (rules) | cancel | again | r (report). `value`: token or message id."""

    action: str
    value: str = ""


class PanelCB(CallbackData, prefix="pn"):
    """v22 staff panel in the bot: home | stats | reports | support | voice | events | find |
    ev_pub / ev_rej (item = event id) | ban (item = user id, value = 1d | 7d | perm) | unban (item = user id)."""

    action: str
    item: int = 0
    value: str = ""


class PlannerCB(CallbackData, prefix="pl"):
    """v22.1 under a deadline reminder: done (item = task id).
    v23 /deadlines list: ldone (item = task id, the list is redrawn)."""

    action: str
    item: int = 0


class QuestCB(CallbackData, prefix="q"):
    """v23 bonus quests in the bot: list | check (item = quest id) | mute | unmute."""

    action: str
    item: int = 0


class AttendCB(CallbackData, prefix="at"):
    """v23 /attendance: mark a class (entry = timetable row, day = YYYY-MM-DD, s = p | a | e)."""

    entry: int
    day: str
    s: str


class GroupSettingsCB(CallbackData, prefix="gs"):
    """v8 group admin panel: anon_on | anon_off | lang_uz | lang_ru | lang_en | close."""

    action: str
