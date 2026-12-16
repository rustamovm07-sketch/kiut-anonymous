from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo

from app.bot.keyboards.callbacks import (
    AdminReportCB,
    AskCB,
    AttendCB,
    ContactCB,
    GroupAnonCB,
    GroupSettingsCB,
    InlinePollCB,
    MenuCB,
    ModerationCB,
    PanelCB,
    PlannerCB,
    QuestCB,
    SupportStaffCB,
)
from app.localization import SUPPORTED_LANGUAGES, t

LANGUAGE_FLAGS = {"uz": "🇺🇿 O‘zbekcha", "ru": "🇷🇺 Русский", "en": "🇬🇧 English"}
# Topics a user can pick in the bot (the app offers the same list; "appeal" is for banned users).
CONTACT_KINDS = ("complaint", "suggestion", "question", "bug", "other")


def app_url(url: str, go: str | None = None) -> str:
    """Mini App link that opens a given part of the app (support.js reads ?go=)."""
    if not url or not go:
        return url
    return f"{url}{'&' if '?' in url else '?'}go={go}"


def open_app(lang: str, url: str) -> InlineKeyboardMarkup | None:
    if not url:
        return None
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text=t(lang, "btn_open_app"), web_app=WebAppInfo(url=url))]]
    )


def task_reminder(lang: str, url: str, task_id: int) -> InlineKeyboardMarkup:
    """v22.1 under a deadline reminder: mark it done right here, or open the list."""
    row = [InlineKeyboardButton(text=t(lang, "btn_task_done"), callback_data=PlannerCB(action="done", item=task_id).pack())]
    if url:
        row.append(InlineKeyboardButton(text=t(lang, "btn_deadlines"), web_app=WebAppInfo(url=app_url(url, "deadlines"))))
    return InlineKeyboardMarkup(inline_keyboard=[row])


def _menu(text: str, action: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=MenuCB(action=action).pack())


def _web(text: str, url: str, go: str | None = None) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, web_app=WebAppInfo(url=app_url(url, go)))


def main_menu(lang: str, url: str, staff: bool = False) -> InlineKeyboardMarkup:
    """v22 home: the app, then the student's day (today / timetable / deadlines), campus
    (news / events / Student Voice), then help, settings and contact. Staff also get their panel."""
    rows: list[list[InlineKeyboardButton]] = []
    if url:
        rows.append([_web(t(lang, "btn_open_app"), url)])
    # v24.1: the personal "anonymous questions" link - the button people share the most
    rows.append([InlineKeyboardButton(text=t(lang, "btn_ask"), callback_data=AskCB(action="mine").pack())])
    if url:  # v23 bonus quests (points / Premium / gifts), v24 Mafia (the game page in the app)
        rows.append([_menu(t(lang, "btn_quests"), "quests"), _web(t(lang, "btn_mafia"), url, "mafia")])
        rows.append([_web(t(lang, "btn_voice_room"), url, "voiceroom")])  # v24.2 the live voice room
    else:
        rows.append([_menu(t(lang, "btn_quests"), "quests")])
    # v23: the whole student day right in the bot (no app needed): today, week, deadlines, attendance
    rows.append([_menu(t(lang, "btn_today"), "today"), _menu(t(lang, "btn_week"), "week")])
    rows.append([_menu(t(lang, "btn_deadlines"), "deadlines"), _menu(t(lang, "btn_attendance"), "attendance")])
    rows.append([_menu(t(lang, "btn_news"), "news"), _menu(t(lang, "btn_events"), "events")])
    if url:
        rows.append([_web(t(lang, "btn_voice"), url, "voice"), _web(t(lang, "btn_timetable"), url, "timetable")])
    rows.append([_menu(t(lang, "btn_help"), "help"), _menu(t(lang, "btn_settings"), "settings")])
    rows.append([_menu(t(lang, "btn_contact"), "contact"), _menu(t(lang, "btn_about"), "about")])
    if staff:
        rows.append([InlineKeyboardButton(text=t(lang, "btn_staff_panel"), callback_data=PanelCB(action="home").pack())])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def help_menu(lang: str, url: str) -> InlineKeyboardMarkup:
    """v22: help groups the reference screens (FAQ, rules, privacy) and the account links."""
    rows = [[_menu(t(lang, "btn_faq"), "faq"), _menu(t(lang, "btn_rules"), "rules")],
            [_menu(t(lang, "btn_privacy"), "privacy"), _menu(t(lang, "btn_contact"), "contact")]]
    if url:
        rows.append([_web(t(lang, "btn_premium"), url, "premium"), _web(t(lang, "btn_profile"), url, "profile")])
    rows.append([_menu(t(lang, "btn_back"), "home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def campus_menu(lang: str, url: str, go: str, refresh: str) -> InlineKeyboardMarkup:
    """Under the bot's "Today" / "News" / "Events" screens: open the full view in the app."""
    rows = []
    if url:
        rows.append([_web(t(lang, "btn_open_in_app"), url, go)])
    rows.append([_menu(t(lang, "btn_refresh"), refresh), _menu(t(lang, "btn_back"), "home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _short(text: str, limit: int = 22) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def tasks_list(lang: str, url: str, tasks: list[dict]) -> InlineKeyboardMarkup:
    """v23 /deadlines: a "✅" button per open task (the list is redrawn), then the app and back."""
    rows = [[InlineKeyboardButton(text=f"✅ {_short(task['title'], 30)}",
                                  callback_data=PlannerCB(action="ldone", item=task["id"]).pack())] for task in tasks]
    if url:
        rows.append([_web(t(lang, "btn_open_in_app"), url, "deadlines")])
    rows.append([_menu(t(lang, "btn_refresh"), "deadlines"), _menu(t(lang, "btn_back"), "home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def attendance_menu(lang: str, url: str, pending: list[dict]) -> InlineKeyboardMarkup:
    """v23 /attendance: for each class waiting for a mark - "✅ 08:30 Math" (was there) and "❌" (missed)."""
    rows = []
    for c in pending:
        day = c["day"]
        rows.append([
            InlineKeyboardButton(text=f"✅ {c['starts']} {_short(c['subject'])}",
                                 callback_data=AttendCB(entry=c["entry_id"], day=day, s="p").pack()),
            InlineKeyboardButton(text="❌", callback_data=AttendCB(entry=c["entry_id"], day=day, s="a").pack()),
        ])
    if url:
        rows.append([_web(t(lang, "btn_open_in_app"), url, "attendance")])
    rows.append([_menu(t(lang, "btn_refresh"), "attendance"), _menu(t(lang, "btn_back"), "home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _qb(text: str, action: str, item: int = 0) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=QuestCB(action=action, item=item).pack())


def share_url(link: str, text: str) -> str:
    from urllib.parse import quote

    return f"https://t.me/share/url?url={quote(link, safe='')}&text={quote(text, safe='')}"


def ask_mine(lang: str, url: str, link: str) -> InlineKeyboardMarkup:
    """v24.1 under "your link": share it (Telegram share sheet) and open the inbox in the app."""
    rows = []
    if link:
        rows.append([InlineKeyboardButton(text=t(lang, "btn_ask_share"), url=share_url(link, t(lang, "ask_share_text")))])
    if url:
        rows.append([_web(t(lang, "btn_ask_inbox"), url, "ask")])
    rows.append([_menu(t(lang, "btn_back"), "home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def ask_cancel(lang: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text=t(lang, "btn_cancel"), callback_data=AskCB(action="cancel").pack())]])


def ask_after_send(lang: str, token: str) -> InlineKeyboardMarkup:
    """After sending: the viral step - get your own link - or write once more."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=t(lang, "btn_ask_get_mine"), callback_data=AskCB(action="mine").pack())],
        [InlineKeyboardButton(text=t(lang, "btn_ask_again"), callback_data=AskCB(action="again", token=token).pack())],
    ])


def ask_new(lang: str, url: str, question_id: int) -> InlineKeyboardMarkup:
    """Under a new anonymous question (to its owner): answer, block the writer, report."""
    rows = [
        [InlineKeyboardButton(text=t(lang, "btn_ask_reply"), callback_data=AskCB(action="reply", item=question_id).pack())],
        [InlineKeyboardButton(text=t(lang, "btn_ask_block"), callback_data=AskCB(action="block", item=question_id).pack()),
         InlineKeyboardButton(text=t(lang, "btn_ask_report"), callback_data=AskCB(action="report", item=question_id).pack())],
    ]
    if url:
        rows.append([_web(t(lang, "btn_ask_inbox"), url, "ask")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def ask_answered(lang: str) -> InlineKeyboardMarkup:
    """Under an answer (to the writer): the viral step again."""
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text=t(lang, "btn_ask_get_mine"), callback_data=AskCB(action="mine").pack())]])


def quest_reminder(lang: str, url: str) -> InlineKeyboardMarkup:
    """v23 under the daily reminder: open the quests (app / bot) or stop the reminder."""
    rows = []
    if url:
        rows.append([_web(t(lang, "btn_quests_open"), url, "quests")])
    rows.append([_qb(t(lang, "btn_quests_in_bot"), "list")])
    rows.append([_qb(t(lang, "btn_quests_mute"), "mute")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def quests_menu(lang: str, url: str, items: list[dict], reminders: bool) -> InlineKeyboardMarkup:
    """v23 /bonus: for each quest still to do - its link and "check" (Telegram / link quests);
    screenshot quests open the app (the photo is sent there)."""
    rows = []
    for q in items:
        if q["status"] in ("approved", "pending"):
            continue
        title = _short(q["title"], 28)
        if q["verify"] == "proof":
            if url:
                rows.append([_web(f"📸 {title}", url, "quests")])
            continue
        line = []
        if q["url"]:
            line.append(InlineKeyboardButton(text=f"↗️ {title}", url=q["url"]))
        line.append(_qb(t(lang, "btn_quest_check"), "check", q["id"]))
        rows.append(line)
    if url:
        rows.append([_web(t(lang, "btn_quests_open"), url, "quests")])
    rows.append([_qb(t(lang, "btn_quests_mute") if reminders else t(lang, "btn_quests_unmute"), "mute" if reminders else "unmute"),
                 _menu(t(lang, "btn_back"), "home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def link_button(text: str, url: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, url=url)


# ---------------------------------------------------------------- v22 staff panel

def _pn(text: str, action: str, item: int = 0, value: str = "") -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=PanelCB(action=action, item=item, value=value).pack())


def panel_home(lang: str, url: str, perms: frozenset[str], counts: dict) -> InlineKeyboardMarkup:
    def label(key: str, n: int | None = None) -> str:
        text = t(lang, key)
        return f"{text} · {n}" if n else text

    buttons: list[InlineKeyboardButton] = []
    if "stats" in perms:
        buttons.append(_pn(label("btn_pn_stats"), "stats"))
    if "reports" in perms:
        buttons.append(_pn(label("btn_pn_reports", counts.get("reports")), "reports"))
    if "support" in perms:
        buttons.append(_pn(label("btn_pn_support", counts.get("support")), "support"))
    if perms & {"voice", "voice_stats"}:
        buttons.append(_pn(label("btn_pn_voice", counts.get("voice")), "voice"))
    if "events" in perms:
        buttons.append(_pn(label("btn_pn_events", counts.get("events")), "events"))
    if "users" in perms:
        buttons.append(_pn(label("btn_pn_find"), "find"))
    rows = [buttons[i:i + 2] for i in range(0, len(buttons), 2)]
    if url:
        if "moderate" in perms:
            rows.append([_web(label("btn_pn_moderation", counts.get("pending")), url, "admin")])
        else:
            rows.append([_web(t(lang, "btn_pn_web"), url, "admin")])
    rows.append([_pn(t(lang, "btn_refresh"), "home"), _menu(t(lang, "btn_pn_exit"), "home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def panel_back(lang: str, url: str = "", go: str | None = None, refresh: str | None = None) -> InlineKeyboardMarkup:
    rows = []
    if url and go:
        rows.append([_web(t(lang, "btn_pn_web"), url, go)])
    row = []
    if refresh:
        row.append(_pn(t(lang, "btn_refresh"), refresh))
    row.append(_pn(t(lang, "btn_pn_back"), "home"))
    rows.append(row)
    return InlineKeyboardMarkup(inline_keyboard=rows)


def panel_event(lang: str, event_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        _pn(t(lang, "btn_pn_publish"), "ev_pub", event_id), _pn(t(lang, "btn_pn_reject"), "ev_rej", event_id),
    ]])


def panel_user(lang: str, user_id: int, banned: bool, perms: frozenset[str]) -> InlineKeyboardMarkup:
    rows = []
    if "ban" in perms:
        if banned:
            rows.append([_pn(t(lang, "btn_pn_unban"), "unban", user_id)])
        else:
            row = [_pn(t(lang, "btn_ban_1d"), "ban", user_id, "1d"), _pn(t(lang, "btn_ban_7d"), "ban", user_id, "7d")]
            if "ban_perm" in perms:
                row.append(_pn(t(lang, "btn_ban_perm"), "ban", user_id, "perm"))
            rows.append(row)
    rows.append([_pn(t(lang, "btn_pn_find_again"), "find"), _pn(t(lang, "btn_pn_back"), "home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def faq_menu(lang: str, url: str) -> InlineKeyboardMarkup:
    """v9 FAQ: the full list in the app, or write to the team."""
    rows = []
    if url:
        rows.append([InlineKeyboardButton(text=t(lang, "btn_faq_app"), web_app=WebAppInfo(url=app_url(url, "faq")))])
    rows.append([_menu(t(lang, "btn_contact"), "contact")])
    rows.append([_menu(t(lang, "btn_back"), "home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def about_menu(lang: str, url: str) -> InlineKeyboardMarkup:
    rows = []
    if url:
        rows.append([InlineKeyboardButton(text=t(lang, "btn_about_app"), web_app=WebAppInfo(url=app_url(url, "about")))])
    rows.append([_menu(t(lang, "btn_contact"), "contact")])
    rows.append([_menu(t(lang, "btn_back"), "home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def back_menu(lang: str, url: str = "", extra: list[list[InlineKeyboardButton]] | None = None) -> InlineKeyboardMarkup:
    rows = list(extra or [])
    if url:
        rows.append([InlineKeyboardButton(text=t(lang, "btn_open_app"), web_app=WebAppInfo(url=url))])
    rows.append([_menu(t(lang, "btn_back"), "home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def settings_menu(lang: str, url: str, notify: dict[str, bool]) -> InlineKeyboardMarkup:
    # v17: "_" not ":" - ":" is aiogram's callback data separator (the settings menu used to crash)
    rows = [[_menu(("✅ " if code == lang else "") + LANGUAGE_FLAGS[code], f"lang_{code}") for code in SUPPORTED_LANGUAGES]]
    for kind in ("matches", "comments", "system"):
        mark = "🔔" if notify.get(kind, True) else "🔕"
        rows.append([_menu(f"{mark} {t(lang, 'btn_notify_' + kind)}", f"notif_{kind}")])
    if url:
        rows.append([InlineKeyboardButton(text=t(lang, "btn_more_settings"), web_app=WebAppInfo(url=app_url(url, "settings")))])
    rows.append([_menu(t(lang, "btn_back"), "home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def contact_kinds(lang: str, banned: bool = False) -> InlineKeyboardMarkup:
    kinds = ("appeal",) if banned else CONTACT_KINDS
    rows = [[InlineKeyboardButton(text=t(lang, f"support_kind_btn_{k}"), callback_data=ContactCB(kind=k).pack())] for k in kinds]
    rows.append([InlineKeyboardButton(text=t(lang, "btn_cancel"), callback_data=ContactCB(kind="cancel").pack())])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def contact_cancel(lang: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text=t(lang, "btn_cancel"), callback_data=ContactCB(kind="cancel").pack())]]
    )


def contact_done(lang: str, url: str) -> InlineKeyboardMarkup:
    rows = []
    if url:
        rows.append([InlineKeyboardButton(text=t(lang, "btn_my_messages"), web_app=WebAppInfo(url=app_url(url, "support")))])
    rows.append([_menu(t(lang, "btn_back"), "home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def support_staff(lang: str, ticket_id: int, url: str = "") -> InlineKeyboardMarkup:
    rows = [[
        InlineKeyboardButton(text=t(lang, "btn_support_answer"), callback_data=SupportStaffCB(action="a", ticket_id=ticket_id).pack()),
        InlineKeyboardButton(text=t(lang, "btn_support_close"), callback_data=SupportStaffCB(action="c", ticket_id=ticket_id).pack()),
    ]]
    if url:
        rows.append([InlineKeyboardButton(text=t(lang, "btn_admin_panel"), web_app=WebAppInfo(url=url))])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def support_user(lang: str, url: str = "") -> InlineKeyboardMarkup:
    rows = [[_menu(t(lang, "btn_contact_again"), "contact")]]
    if url:
        rows.append([InlineKeyboardButton(text=t(lang, "btn_my_messages"), web_app=WebAppInfo(url=app_url(url, "support")))])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def appeal(lang: str) -> InlineKeyboardMarkup:
    """Under a ban message: write an appeal to the team."""
    return InlineKeyboardMarkup(inline_keyboard=[[_menu(t(lang, "btn_appeal"), "contact")]])


def moderation_actions(lang: str, target: str, item_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                _cb(t(lang, "btn_approve"), ModerationCB(target=target, item_id=item_id, approve=True)),
                _cb(t(lang, "btn_reject"), ModerationCB(target=target, item_id=item_id, approve=False)),
            ]
        ]
    )


def _cb(text: str, data) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=data.pack())


# ---------------------------------------------------------------- v8 growth

def bot_link(bot_username: str, payload: str | None = None) -> str:
    base = f"https://t.me/{bot_username.lstrip('@')}"
    return f"{base}?start={payload}" if payload else base


def invite_card(lang: str, link: str) -> InlineKeyboardMarkup:
    """Under an invite sent with inline mode: open the bot with the sender's referral code."""
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=t(lang, "btn_inline_join"), url=link)]])


def poll_keyboard(lang: str, token: str, options: list[str], counts: list[int], link: str) -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton(text=f"{text} · {n}" if n else text,
                                  callback_data=InlinePollCB(token=token, option=i).pack())]
            for i, (text, n) in enumerate(zip(options, counts))]
    rows.append([InlineKeyboardButton(text=t(lang, "btn_poll_make_own"), url=link)])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def group_welcome(lang: str, bot_username: str, token: str, anon: bool = True) -> InlineKeyboardMarkup:
    rows = []
    if anon:
        rows.append([InlineKeyboardButton(text=t(lang, "btn_group_anon"), url=bot_link(bot_username, f"ga_{token}"))])
    rows.append([InlineKeyboardButton(text=t(lang, "btn_group_open_bot"), url=bot_link(bot_username, "grp"))])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def group_anon_post(lang: str, bot_username: str, token: str, msg_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text=t(lang, "btn_group_anon_reply"), url=bot_link(bot_username, f"ga_{token}")),
        _cb(t(lang, "btn_group_report"), GroupAnonCB(action="r", value=str(msg_id))),
    ]])


def group_settings(lang: str, anon: bool, group_lang: str) -> InlineKeyboardMarkup:
    toggle = GroupSettingsCB(action="anon_off" if anon else "anon_on")
    rows = [[_cb(t(lang, "btn_group_anon_off" if anon else "btn_group_anon_on"), toggle)]]
    rows.append([_cb(("✅ " if code == group_lang else "") + LANGUAGE_FLAGS[code], GroupSettingsCB(action=f"lang_{code}"))
                 for code in SUPPORTED_LANGUAGES])
    rows.append([_cb(t(lang, "btn_close"), GroupSettingsCB(action="close"))])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def anon_accept(lang: str, token: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [_cb(t(lang, "btn_group_accept_rules"), GroupAnonCB(action="accept", value=token))],
        [_cb(t(lang, "btn_cancel"), GroupAnonCB(action="cancel"))],
    ])


def anon_cancel(lang: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[_cb(t(lang, "btn_cancel"), GroupAnonCB(action="cancel"))]])


def anon_again(lang: str, token: str, url: str = "") -> InlineKeyboardMarkup:
    rows = [[_cb(t(lang, "btn_group_anon_again"), GroupAnonCB(action="again", value=token))]]
    if url:
        rows.append([InlineKeyboardButton(text=t(lang, "btn_open_app"), web_app=WebAppInfo(url=url))])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_report_actions(lang: str, report_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                _cb(t(lang, "btn_ban_1d"), AdminReportCB(report_id=report_id, action="1d")),
                _cb(t(lang, "btn_ban_7d"), AdminReportCB(report_id=report_id, action="7d")),
            ],
            [
                _cb(t(lang, "btn_ban_perm"), AdminReportCB(report_id=report_id, action="perm")),
                _cb(t(lang, "btn_dismiss"), AdminReportCB(report_id=report_id, action="dismiss")),
            ],
        ]
    )
