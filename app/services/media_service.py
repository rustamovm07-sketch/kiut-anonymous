"""v6: profile photos and 24-hour photo stories.

Every upload is decoded and re-encoded with Pillow: only real JPEG/PNG/WebP images are
accepted, EXIF data (GPS location, phone model ...) is dropped, the size is capped and the
file gets a random name. Files live in MEDIA_DIR (photos/, stories/), outside the code.
"""

from __future__ import annotations

import base64
import binascii
import io
import logging
import secrets
from datetime import timedelta
from pathlib import Path

from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.text import clean_text, contains_link
from app.database.base import utcnow
from app.database.models import Story, StoryView, User
from app.services import profile_service
from app.services.errors import ServiceError

logger = logging.getLogger(__name__)

MAX_UPLOAD_BYTES = 6 * 1024 * 1024
MAX_PIXELS = 40_000_000  # decompression-bomb guard
PHOTO_SIDE = 720
STORY_SIDE = 1280
STORY_HOURS = 24
CAPTION_MAX = 200
CHAT_SIDE = 1600
# v9: chat photos / voice (1-5 days); v22.1: listing photos; v23: quest screenshots (admins only, removed after review)
FOLDERS = ("photos", "stories", "chat", "market", "proofs")
PRIVATE_FOLDERS = ("chat", "proofs")
# file extension -> content type served by /media
MEDIA_TYPES = {
    ".jpg": "image/jpeg", ".mp3": "audio/mpeg", ".ogg": "audio/ogg", ".webm": "audio/webm",
    ".m4a": "audio/mp4", ".wav": "audio/wav",
}
AUDIO_EXT = {"audio/mpeg": ".mp3", "audio/ogg": ".ogg", "audio/webm": ".webm", "audio/mp4": ".m4a", "audio/wav": ".wav"}


def _decode(raw: str) -> bytes:
    if not isinstance(raw, str) or len(raw) > MAX_UPLOAD_BYTES * 4 // 3 + 64:
        raise ServiceError("image_too_large", 413)
    if raw.startswith("data:") and "," in raw:
        raw = raw.split(",", 1)[1]
    try:
        return base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError):
        raise ServiceError("image_failed")


def process_image(raw: str, max_side: int) -> bytes:
    """base64 image -> clean JPEG bytes (EXIF removed, orientation applied, resized)."""
    from PIL import Image, ImageOps, UnidentifiedImageError

    data = _decode(raw)
    if not data:
        raise ServiceError("image_failed")
    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    try:
        with Image.open(io.BytesIO(data)) as img:
            if img.format not in ("JPEG", "PNG", "WEBP"):
                raise ServiceError("image_failed")
            img = ImageOps.exif_transpose(img)
            if img.mode not in ("RGB", "L"):
                background = Image.new("RGB", img.size, (12, 12, 18))
                rgba = img.convert("RGBA")
                background.paste(rgba, mask=rgba.split()[-1])
                img = background
            img = img.convert("RGB")
            img.thumbnail((max_side, max_side))
            out = io.BytesIO()
            img.save(out, "JPEG", quality=85, optimize=True, progressive=True)
            return out.getvalue()
    except ServiceError:
        raise
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        raise ServiceError("image_failed")


def _folder(settings: Settings, folder: str) -> Path:
    assert folder in FOLDERS
    path = settings.media_path / folder
    path.mkdir(parents=True, exist_ok=True)
    return path


def save_file(settings: Settings, folder: str, data: bytes, ext: str = ".jpg") -> str:
    assert ext in MEDIA_TYPES
    name = secrets.token_urlsafe(18) + ext
    (_folder(settings, folder) / name).write_bytes(data)
    return name


def media_type(name: str) -> str:
    return MEDIA_TYPES.get(name[name.rfind("."):] if "." in name else "", "application/octet-stream")


def delete_file(settings: Settings, folder: str, name: str | None) -> None:
    if not name or "/" in name or "\\" in name or name.startswith("."):
        return
    try:
        (_folder(settings, folder) / name).unlink(missing_ok=True)
    except OSError as exc:
        logger.warning("could not delete %s/%s: %s", folder, name, exc)


def media_file(settings: Settings, folder: str, name: str) -> Path | None:
    """Path of an uploaded file, or None for anything that is not a plain stored name."""
    if folder not in FOLDERS or len(name) > 64:
        return None
    ext = name[name.rfind("."):] if "." in name else ""
    if ext not in MEDIA_TYPES or (folder != "chat" and ext != ".jpg"):
        return None
    if not all(c.isalnum() or c in "-_." for c in name) or name.startswith("."):
        return None
    path = settings.media_path / folder / name
    return path if path.is_file() else None


# ------------------------------------------------------------------ photo

async def set_photo(session: AsyncSession, settings: Settings, user: User, raw: str) -> str:
    data = process_image(raw, PHOTO_SIDE)
    profile = await profile_service.ensure_profile(session, user.id)
    old = profile.photo
    profile.photo = save_file(settings, "photos", data)
    await session.commit()
    delete_file(settings, "photos", old)
    return profile_service.photo_url(profile) or ""


async def remove_photo(session: AsyncSession, settings: Settings, user: User) -> None:
    profile = await profile_service.get_profile(session, user.id)
    if profile is None or not profile.photo:
        return
    old = profile.photo
    profile.photo = None
    await session.commit()
    delete_file(settings, "photos", old)


# ---------------------------------------------------------------- stories

def stories_per_day(settings: Settings, user: User) -> int:
    from app.core import plans

    return plans.of(settings, user).stories  # v17: by tier


async def posted_today(session: AsyncSession, user_id: int) -> int:
    since = utcnow() - timedelta(hours=24)
    return int(await session.scalar(
        select(func.count(Story.id)).where(Story.user_id == user_id, Story.created_at >= since)
    ) or 0)


async def create_story(session: AsyncSession, settings: Settings, user: User, raw: str, caption: str = "") -> Story:
    caption = clean_text(caption or "", CAPTION_MAX).strip()
    if len(caption) > CAPTION_MAX:
        raise ServiceError("too_long")
    if caption and settings.chat_block_links and contains_link(caption):
        raise ServiceError("links_blocked")
    if await posted_today(session, user.id) >= stories_per_day(settings, user):
        raise ServiceError("story_limit", 402 if not user.has_premium() else 429)
    data = process_image(raw, STORY_SIDE)
    now = utcnow()
    story = Story(user_id=user.id, file=save_file(settings, "stories", data), caption=caption,
                  views=0, likes=0, reports=0, hidden=False, created_at=now,
                  expires_at=now + timedelta(hours=STORY_HOURS))
    session.add(story)
    await session.commit()
    return story


def _iso(value) -> str:
    """UTC time with its offset (SQLite gives naive datetimes back)."""
    from datetime import timezone

    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.isoformat()


def story_payload(story: Story, seen: bool = False, liked: bool = False, own: bool = False) -> dict:
    data = {
        "id": story.id,
        "url": f"/media/stories/{story.file}",
        "caption": story.caption,
        "created": _iso(story.created_at),
        "expires": _iso(story.expires_at),
        "seen": seen,
        "liked": liked,
    }
    if own:
        data.update(views=story.views, likes=story.likes)
    return data


async def active_stories(session: AsyncSession, exclude_users: set[int], limit: int = 300) -> list[Story]:
    now = utcnow()
    stmt = (
        select(Story)
        .join(User, User.id == Story.user_id)
        .where(Story.expires_at > now, Story.hidden.is_(False), User.is_banned.is_(False))
        .order_by(Story.created_at.desc())
        .limit(limit)
    )
    if exclude_users:
        stmt = stmt.where(Story.user_id.not_in(exclude_users))
    return list((await session.execute(stmt)).scalars())


async def users_with_stories(session: AsyncSession, user_ids: list[int]) -> set[int]:
    """Which of these people have a live story right now (story ring on their avatar)."""
    if not user_ids:
        return set()
    rows = await session.execute(
        select(Story.user_id)
        .where(Story.user_id.in_(user_ids), Story.expires_at > utcnow(), Story.hidden.is_(False))
        .distinct()
    )
    return set(rows.scalars())


async def my_story_marks(session: AsyncSession, viewer_id: int, story_ids: list[int]) -> dict[int, StoryView]:
    if not story_ids:
        return {}
    rows = await session.execute(
        select(StoryView).where(StoryView.viewer_id == viewer_id, StoryView.story_id.in_(story_ids))
    )
    return {v.story_id: v for v in rows.scalars()}


async def get_story(session: AsyncSession, story_id: int) -> Story | None:
    story = await session.get(Story, story_id)
    if story is None or story.hidden or story.expires_at <= utcnow():
        return None
    return story


async def _mark(session: AsyncSession, story: Story, viewer_id: int) -> StoryView:
    row = await session.scalar(
        select(StoryView).where(StoryView.story_id == story.id, StoryView.viewer_id == viewer_id)
    )
    if row is None:
        row = StoryView(story_id=story.id, viewer_id=viewer_id, liked=False, reported=False)
        session.add(row)
        try:
            await session.flush()
        except IntegrityError:
            await session.rollback()
            row = await session.scalar(
                select(StoryView).where(StoryView.story_id == story.id, StoryView.viewer_id == viewer_id)
            )
            return row
        await session.execute(update(Story).where(Story.id == story.id).values(views=Story.views + 1))
    return row


async def view_story(session: AsyncSession, viewer: User, story_id: int) -> None:
    story = await get_story(session, story_id)
    if story is None:
        raise ServiceError("not_found", 404)
    if story.user_id != viewer.id:
        await _mark(session, story, viewer.id)
        await session.commit()


async def like_story(session: AsyncSession, viewer: User, story_id: int) -> tuple[Story, bool]:
    """Toggle a like. -> (story, liked now)."""
    story = await get_story(session, story_id)
    if story is None:
        raise ServiceError("not_found", 404)
    if story.user_id == viewer.id:
        raise ServiceError("self", 409)
    row = await _mark(session, story, viewer.id)
    row.liked = not row.liked
    await session.execute(
        update(Story).where(Story.id == story.id).values(likes=Story.likes + (1 if row.liked else -1))
    )
    await session.commit()
    await session.refresh(story)
    return story, row.liked


async def story_viewers(session: AsyncSession, owner: User, story_id: int) -> dict:
    """Who saw the story: the count for everyone, the list is Premium."""
    story = await session.get(Story, story_id)
    if story is None or story.user_id != owner.id:
        raise ServiceError("not_found", 404)
    data = {"views": story.views, "likes": story.likes, "premium": owner.has_premium(), "items": []}
    if owner.has_premium():
        rows = await session.execute(
            select(StoryView.viewer_id, StoryView.liked, StoryView.created_at)
            .where(StoryView.story_id == story.id)
            .order_by(StoryView.created_at.desc()).limit(200)
        )
        data["items"] = [{"id": uid, "liked": liked, "at": _iso(at)} for uid, liked, at in rows]
    return data


async def delete_story(session: AsyncSession, settings: Settings, user: User, story_id: int, staff: bool = False) -> None:
    story = await session.get(Story, story_id)
    if story is None or (story.user_id != user.id and not staff):
        raise ServiceError("not_found", 404)
    name = story.file
    await session.delete(story)
    await session.commit()
    delete_file(settings, "stories", name)


async def report_story(session: AsyncSession, settings: Settings, viewer: User, story_id: int) -> tuple[Story, bool]:
    """-> (story, hidden now). Distinct reports above the threshold hide the story."""
    story = await get_story(session, story_id)
    if story is None:
        raise ServiceError("not_found", 404)
    if story.user_id == viewer.id:
        raise ServiceError("self", 409)
    row = await _mark(session, story, viewer.id)
    if row.reported:
        raise ServiceError("duplicate", 409)
    row.reported = True
    story.reports += 1
    hidden_now = story.reports >= settings.content_auto_hide_reports and not story.hidden
    if hidden_now:
        story.hidden = True
    await session.commit()
    return story, hidden_now


async def cleanup_expired(session: AsyncSession, settings: Settings) -> int:
    """Delete expired stories and their files."""
    now = utcnow()
    rows = list((await session.execute(select(Story.id, Story.file).where(Story.expires_at <= now))).all())
    if not rows:
        return 0
    await session.execute(delete(Story).where(Story.id.in_([r[0] for r in rows])))
    await session.commit()
    for _, name in rows:
        delete_file(settings, "stories", name)
    return len(rows)


async def delete_user_media(session: AsyncSession, settings: Settings, user_id: int) -> None:
    """Account deletion: remove the photo and story files (rows go with the user)."""
    profile = await profile_service.get_profile(session, user_id)
    if profile is not None and profile.photo:
        delete_file(settings, "photos", profile.photo)
    for name in (await session.execute(select(Story.file).where(Story.user_id == user_id))).scalars():
        delete_file(settings, "stories", name)
    from app.services import chat_history_service  # v9: photos / voice messages they sent

    for name in await chat_history_service.files_of_user(session, user_id):
        delete_file(settings, "chat", name)
    from app.services import groupchat_service  # v10.5: group photos / voice messages

    for name in await groupchat_service.files_of_user(session, user_id):
        delete_file(settings, "chat", name)
    from app.database.models import MarketListing  # v22.1: listing photos

    for name in (await session.execute(select(MarketListing.photo).where(
            MarketListing.user_id == user_id, MarketListing.photo.is_not(None)))).scalars():
        delete_file(settings, "market", name)
    from app.database.models import QuestClaim  # v23: quest screenshots waiting for review

    for name in (await session.execute(select(QuestClaim.proof).where(
            QuestClaim.user_id == user_id, QuestClaim.proof.is_not(None)))).scalars():
        delete_file(settings, "proofs", name)
