"""v22 student planner: a personal timetable, deadlines / exams and reminder preferences.

Everything here is private to its owner: no other student and no staff endpoint reads it
(only aggregate counts appear in the admin statistics). Times of classes are kept as Tashkent
wall-clock "HH:MM" strings with a weekday, because a timetable repeats every week.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base, BigIntPK, UTCDateTime, utcnow

CLASS_KINDS = ("lecture", "seminar", "lab", "practice", "other")
WEEK_PARITY = ("all", "odd", "even")
TASK_KINDS = ("assignment", "exam", "midterm", "final", "quiz", "project", "other")
REMINDER_CHOICES = (0, 10, 15, 30, 60)  # minutes before a class (0 = off)
ATTENDANCE_STATUSES = ("present", "absent", "excused")  # "excused" = missed with a reason (not counted)
ABSENCE_LIMITS = (0, 10, 15, 20, 25, 30)  # warn at this share of missed classes, % (0 = off)


class TimetableEntry(Base):
    __tablename__ = "timetable_entries"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    weekday: Mapped[int] = mapped_column(Integer)  # 0 = Monday ... 6 = Sunday
    starts: Mapped[str] = mapped_column(String(5))  # "08:30", Tashkent time
    ends: Mapped[str] = mapped_column(String(5))
    subject: Mapped[str] = mapped_column(String(80))
    kind: Mapped[str] = mapped_column(String(12), default="lecture")
    room: Mapped[str] = mapped_column(String(40), default="")
    teacher: Mapped[str] = mapped_column(String(80), default="")
    parity: Mapped[str] = mapped_column(String(4), default="all")  # every week / odd / even ISO weeks
    last_reminded: Mapped[str | None] = mapped_column(String(10))  # Tashkent date of the last reminder
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    __table_args__ = (Index("ix_timetable_entries_weekday_starts", "weekday", "starts"),)


class PlannerTask(Base):
    """A deadline: homework, an exam, a project... Reminded a day and two hours before."""

    __tablename__ = "planner_tasks"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(120))
    subject: Mapped[str] = mapped_column(String(80), default="")
    kind: Mapped[str] = mapped_column(String(12), default="assignment")
    note: Mapped[str] = mapped_column(Text, default="")
    due_at: Mapped[datetime] = mapped_column(UTCDateTime)
    done: Mapped[bool] = mapped_column(Boolean, default=False)
    done_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    remind_stage: Mapped[int] = mapped_column(Integer, default=0)  # 0 none, 1 a day before sent, 2 two hours before sent
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    __table_args__ = (Index("ix_planner_tasks_open_due", "done", "due_at"),)


class PlannerPrefs(Base):
    __tablename__ = "planner_prefs"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    class_reminder: Mapped[int] = mapped_column(Integer, default=15)  # minutes, 0 = off
    task_reminders: Mapped[bool] = mapped_column(Boolean, default=True)
    # v22.1: the university counts study weeks from the semester start, not ISO weeks - the student
    # says which week it is now and we flip the ISO parity if needed.
    week_flip: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    morning_digest: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")  # 07:00 "today" message
    digest_sent: Mapped[str | None] = mapped_column(String(10))  # Tashkent date of the last morning message
    # A code the owner can give classmates to copy the timetable (no names or ids are shown).
    share_code: Mapped[str | None] = mapped_column(String(12), unique=True)
    # v23 attendance: warn when the missed share of a subject reaches this % (0 = off)
    absence_limit: Mapped[int] = mapped_column(Integer, default=25, server_default="25")
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)


class AttendanceMark(Base):
    """v23: "was I at this class?" - one mark per class slot (subject + Tashkent date + start).

    Keyed by the subject, not by the timetable row: a class can be edited or deleted later and
    its marks still count for the subject. Private to the owner like the rest of the planner."""

    __tablename__ = "attendance_marks"

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    subject: Mapped[str] = mapped_column(String(80))
    day: Mapped[str] = mapped_column(String(10))  # Tashkent date "YYYY-MM-DD"
    starts: Mapped[str] = mapped_column(String(5))
    status: Mapped[str] = mapped_column(String(8))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    __table_args__ = (UniqueConstraint("user_id", "day", "starts", "subject", name="uq_attendance_slot"),)
