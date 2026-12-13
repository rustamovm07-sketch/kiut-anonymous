from aiogram import Router

from app.bot.handlers import admin, errors, group, inline_mode, menu, moderation, payments, start


def get_routers() -> list[Router]:
    # group.router comes early: it takes every group message (so the private menu never answers
    # in a group). start.router ends with a catch-all handler, so it must be last.
    return [errors.router, group.router, inline_mode.router, admin.router, moderation.router, payments.router,
            menu.router, start.router]
