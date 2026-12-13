from aiogram.filters import BaseFilter

from app.core.config import get_settings


class IsAdmin(BaseFilter):
    async def __call__(self, message_or_callback) -> bool:
        user = getattr(message_or_callback, "from_user", None)
        return user is not None and user.id in get_settings().admin_id_set
