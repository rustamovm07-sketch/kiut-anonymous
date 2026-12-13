"""v21 campus modules: Student Voice, events, student market and the study hub.

Privacy notes
- Student Voice: the author of a case is kept in a separate table (``voice_case_owners``). Staff
  endpoints read ``voice_cases`` only; for an anonymous case nothing links it to a person there.
  The owner row is used only to show "my cases" and to send status notifications.
- Market / study: listings and resources show the author's chat profile (nickname), never the
  Telegram account. Contact goes through the existing chat invite (the other side must accept).
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, BigIntPK, UTCDateTime, utcnow

# ------------------------------------------------------------------ Student Voice

VOICE_NEW = "new"
VOICE_REVIEW = "under_review"
VOICE_NEED_INFO = "needs_info"
VOICE_ANSWERED = "response_provided"
VOICE_CLOSED = "closed"
VOICE_REJECTED = "rejected"
VOICE_STATUSES = (VOICE_NEW, VOICE_REVIEW, VOICE_NEED_INFO, VOICE_ANSWERED, VOICE_CLOSED, VOICE_REJECTED)
VOICE_CATEGORIES = ("study", "teachers", "schedule", "facilities", "canteen", "dormitory", "it", "finance",
                    "safety", "events", "other")
VOICE_KINDS = ("suggestion", "complaint", "issue")


class VoiceCase(Base):
    """One suggestion / complaint / issue. Holds NO link to its author (see VoiceCaseOwner)."""

    __tablename__ = "voice_cases"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(12), unique=True)  # public reference, e.g. "V7K2QX"
    kind: Mapped[str] = mapped_column(String(16), default="suggestion")
    category: Mapped[str] = mapped_column(String(16), default="other")
    faculty: Mapped[str | None] = mapped_column(String(32))
    title: Mapped[str] = mapped_column(String(120))
    text: Mapped[str] = mapped_column(Text)
    anonymous: Mapped[bool] = mapped_column(Boolean, default=True)
    # Identified cases only: the name the student chose to show (their chat nickname at submit time).
    author_label: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(20), default=VOICE_NEW)
    response: Mapped[str | None] = mapped_column(Text)
    responded_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    closed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)

    __table_args__ = (Index("ix_voice_cases_status_created", "status", "created_at"),)


class VoiceCaseOwner(Base):
    """Who submitted a case. Never joined by staff endpoints."""

    __tablename__ = "voice_case_owners"

    case_id: Mapped[int] = mapped_column(ForeignKey("voice_cases.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)


class VoiceUpdate(Base):
    """Timeline of a case: status changes, staff answers, the student's extra information."""

    __tablename__ = "voice_updates"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("voice_cases.id", ondelete="CASCADE"), index=True)
    author: Mapped[str] = mapped_column(String(8))  # student | staff
    status: Mapped[str | None] = mapped_column(String(20))  # the new status, when it changed
    text: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


# ------------------------------------------------------------------ events

EVENT_PENDING = "pending"  # submitted by a student, waiting for a moderator
EVENT_PUBLISHED = "published"
EVENT_REJECTED = "rejected"
EVENT_CANCELLED = "cancelled"
EVENT_STATUSES = (EVENT_PENDING, EVENT_PUBLISHED, EVENT_REJECTED, EVENT_CANCELLED)
EVENT_CATEGORIES = ("academic", "career", "sport", "culture", "club", "volunteer", "other")


class CampusEvent(Base):
    __tablename__ = "campus_events"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(Text, default="")
    category: Mapped[str] = mapped_column(String(16), default="other")
    venue: Mapped[str] = mapped_column(String(120), default="")
    organizer: Mapped[str] = mapped_column(String(80), default="")
    starts_at: Mapped[datetime] = mapped_column(UTCDateTime, index=True)
    ends_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    capacity: Mapped[int | None] = mapped_column(Integer)
    # "Official" can be set only by staff, and only for events the university really runs.
    official: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(12), default=EVENT_PENDING)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)

    __table_args__ = (Index("ix_campus_events_status_starts", "status", "starts_at"),)


class EventRegistration(Base):
    __tablename__ = "event_registrations"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("campus_events.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    reminded: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    __table_args__ = (UniqueConstraint("event_id", "user_id"),)


# ------------------------------------------------------------------ market

LISTING_ACTIVE = "active"
LISTING_CLOSED = "closed"  # sold / found / no longer needed (by the author)
LISTING_HIDDEN = "hidden"  # by a moderator or after reports
LISTING_STATUSES = (LISTING_ACTIVE, LISTING_CLOSED, LISTING_HIDDEN)
LISTING_CATEGORIES = ("books", "supplies", "electronics", "lost", "found", "services", "housing", "other")


class MarketListing(Base):
    __tablename__ = "market_listings"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    category: Mapped[str] = mapped_column(String(16), default="other")
    title: Mapped[str] = mapped_column(String(100))
    description: Mapped[str] = mapped_column(Text, default="")
    price: Mapped[int | None] = mapped_column(Integer)  # so'm, information only - no payments in the app
    status: Mapped[str] = mapped_column(String(8), default=LISTING_ACTIVE)
    reports: Mapped[int] = mapped_column(Integer, default=0)
    # v22.1 lost & found: where and when (both optional) and one photo (media/market/<name>.jpg)
    place: Mapped[str] = mapped_column(String(80), default="", server_default="")
    happened_on: Mapped[str | None] = mapped_column(String(10))  # YYYY-MM-DD
    photo: Mapped[str | None] = mapped_column(String(64))
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)

    __table_args__ = (Index("ix_market_listings_status_created", "status", "created_at"),)


# ------------------------------------------------------------------ study hub

STUDY_VISIBLE = "visible"
STUDY_HIDDEN = "hidden"
RESOURCE_KINDS = ("link", "note")


class StudyGroup(Base):
    __tablename__ = "study_groups"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(80))
    subject: Mapped[str] = mapped_column(String(80), default="")
    faculty: Mapped[str | None] = mapped_column(String(32))
    course: Mapped[int | None] = mapped_column(Integer)
    description: Mapped[str] = mapped_column(Text, default="")
    members: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(8), default=STUDY_VISIBLE)
    reports: Mapped[int] = mapped_column(Integer, default=0)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class StudyMember(Base):
    __tablename__ = "study_members"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    group_id: Mapped[int] = mapped_column(ForeignKey("study_groups.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    __table_args__ = (UniqueConstraint("group_id", "user_id"),)


class StudyResource(Base):
    """A link (https only) or a short note. No file uploads: see docs/SECURITY.md."""

    __tablename__ = "study_resources"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    group_id: Mapped[int | None] = mapped_column(ForeignKey("study_groups.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    kind: Mapped[str] = mapped_column(String(8), default="link")
    title: Mapped[str] = mapped_column(String(120))
    subject: Mapped[str] = mapped_column(String(80), default="")
    faculty: Mapped[str | None] = mapped_column(String(32))
    course: Mapped[int | None] = mapped_column(Integer)
    url: Mapped[str | None] = mapped_column(String(500))
    body: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(8), default=STUDY_VISIBLE)
    reports: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


# ------------------------------------------------------------------ KIUT news (official site)

class NewsItem(Base):
    """A headline from the university's public news page (kiut.uz). Only the title, a short
    excerpt, the date, the thumbnail address and the link are kept - the article stays on kiut.uz."""

    __tablename__ = "campus_news"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    lang: Mapped[str] = mapped_column(String(4))
    url: Mapped[str] = mapped_column(String(400), unique=True)
    title: Mapped[str] = mapped_column(String(300))
    excerpt: Mapped[str] = mapped_column(Text, default="")
    image: Mapped[str | None] = mapped_column(String(400))
    published_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    hidden: Mapped[bool] = mapped_column(Boolean, default=False)  # staff can hide an item
    fetched_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    __table_args__ = (Index("ix_campus_news_lang_published", "lang", "published_at"),)


# ------------------------------------------------------------------ reports (market + study)

class CampusReport(Base):
    """One person's report of a listing / resource / study group (once per person and item)."""

    __tablename__ = "campus_reports"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    target: Mapped[str] = mapped_column(String(12))  # listing | resource | group
    target_id: Mapped[int] = mapped_column(Integer, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    reason: Mapped[str] = mapped_column(String(16), default="other")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    __table_args__ = (UniqueConstraint("target", "target_id", "user_id"),)
