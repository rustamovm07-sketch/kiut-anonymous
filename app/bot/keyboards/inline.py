from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo

from app.bot.keyboards.callbacks import (
    AdminReportCB,
    ContactCB,
    GroupAnonCB,
    GroupSettingsCB,
    InlinePollCB,
    MenuCB,
    ModerationCB,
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


def _menu(text: str, action: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=MenuCB(action=action).pack())


def main_menu(lang: str, url: str) -> InlineKeyboardMarkup:
    """/start: open the app, then help / settings / contact / rules / premium / invite."""
    rows: list[list[InlineKeyboardButton]] = []
    if url:
        rows.append([InlineKeyboardButton(text=t(lang, "btn_open_app"), web_app=WebAppInfo(url=url))])
    rows.append([_menu(t(lang, "btn_help"), "help"), _menu(t(lang, "btn_faq"), "faq")])
    rows.append([_menu(t(lang, "btn_contact"), "contact"), _menu(t(lang, "btn_settings"), "settings")])
    rows.append([_menu(t(lang, "btn_rules"), "rules")])
    if url:
        rows.append([
            InlineKeyboardButton(text=t(lang, "btn_premium"), web_app=WebAppInfo(url=app_url(url, "premium"))),
            InlineKeyboardButton(text=t(lang, "btn_profile"), web_app=WebAppInfo(url=app_url(url, "profile"))),
        ])
    rows.append([_menu(t(lang, "btn_about"), "about"), _menu(t(lang, "btn_privacy"), "privacy")])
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
