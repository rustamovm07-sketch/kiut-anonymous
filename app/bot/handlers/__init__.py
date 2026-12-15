from aiogram import Router

from app.bot.handlers import admin, errors, group, inline_mode, mafia, menu, moderation, panel, payments, start


def get_routers() -> list[Router]:
    # group.router comes early: it takes every group message (so the private menu never answers
    # in a group); v24 mafia.router (group /mafia commands + buttons) goes right before it.
    # v22: panel.router (staff panel, /admin) before the old ADMIN_IDS commands.
    # start.router ends with a catch-all handler, so it must be last.
    return [errors.router, mafia.router, group.router, inline_mode.router, panel.router, admin.router, moderation.router,
            payments.router, menu.router, start.router]
