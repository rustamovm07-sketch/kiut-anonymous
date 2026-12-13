# KIUT Anonymous — bot audit (v22)

Date: 2026-12-13. Scope: the Telegram bot layer (`app/bot/`), the services it calls, and the
Mini App pieces touched in v22. The audit was done together with the v22 release (official KIUT
look, student planner, new bot menu and staff panel). No user data was removed: v22 only adds three
new tables (`timetable_entries`, `planner_tasks`, `planner_prefs`).

## 1. Findings fixed in v22

| # | Area | Problem | Fix |
|---|------|---------|-----|
| 1 | Throttling | The "too many requests" warning could be posted **into groups** where the bot is a member, so one spammer made the bot spam the group. | Warnings are only sent in private chats; in groups excess messages are dropped silently. (`middlewares/throttling.py`) |
| 2 | Inline mode | Inline queries were not rate limited. Every query can create a poll draft, so one client could flood the database. | Inline queries have their own limit (3× the message limit) and excess queries are dropped. The middleware is registered for `inline_query`. (`bot/main.py`) |
| 3 | Error handler | For callbacks on old or inaccessible messages, the error reply itself raised a new error. Errors from group messages were answered inside the group. | Callback errors are answered with a toast (`callback_query.answer`); message errors are answered only in private chats. (`handlers/errors.py`) |
| 4 | Moderation | Editing a moderation card that had already been edited or deleted raised an exception and the moderator's action looked like it failed. | `edit_text` / `edit_reply_markup` are wrapped and failures are ignored after the action is saved. (`handlers/moderation.py`) |
| 5 | Permissions | Report action buttons were limited to `ADMIN_IDS` by a router-wide filter, so moderators who see reports in the Mini App could not act on them in the bot. | Every report action checks the role permission (`reports`; permanent ban needs `ban_perm`). (`handlers/admin.py`) |
| 6 | Language | Every new user started in English. | The first language follows the Telegram client language (uz / ru / en, English otherwise), in the bot and in the Mini App. (`user_service.start_language`) |
| 7 | Staff panel | Staff had to remember text commands; university viewers had no bot entry at all. | New role-aware `/admin` panel: statistics, reports, support, Student Voice, events, user search, ban/unban. Each button appears only for roles that hold the permission. (`handlers/panel.py`) |
| 8 | Dashboard | The admin dashboard still counted dating profiles although dating is hidden. | Replaced by "timetable users". |

## 2. Architecture after v22

- **Routers** (order matters): errors → group → inline → **panel** → admin → moderation →
  payments → menu → start. The panel router is limited to private chats.
- **Home menu**: open app · Today · Timetable · News · Events · Student Voice · Deadlines ·
  Help · Settings · Contact · About, plus the staff panel button for staff.
- **New commands**: `/today`, `/news`, `/events`; `/admin` (and `/panel`) for staff. The old admin
  command list moved to `/commands`.
- **Deep links**: buttons can open a Mini App screen directly (`?go=timetable`, `deadlines`,
  `planner`, `gpa`, `links`, `news`, `events`, `voice`, `admin`).
- **Reminders**: the maintenance loop checks every minute for classes starting soon (lead time
  chosen by the student: 10/15/30/60 minutes or off) and deadlines (a day before and two hours
  before). Each reminder is sent once.

## 3. Privacy notes

- Timetables and deadlines are private: only the owner can read or change them (other users get 404).
- The staff panel shows Student Voice cases without authors; `uni_viewer` sees numbers only.
- The bot states it is a student project and not an official university service.

## 4. Recommendations (not changed by v22)

1. Decide the moderator policy for reading chats in reports (one test, `test_v10`, still expects
   the old rule and fails until the policy is decided).
2. Add the official timetable import when the university gives an API for cabinet.kiut.uz; today
   students enter classes themselves.
