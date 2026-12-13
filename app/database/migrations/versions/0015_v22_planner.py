"""v22 student planner: timetable, deadlines, reminder preferences (new tables only)

Revision ID: e5b7c9d1f3a2
Revises: d4a6b8c0e2f1
Create Date: 2026-12-13 18:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import app.database.base


revision: str = 'e5b7c9d1f3a2'
down_revision: Union[str, None] = 'd4a6b8c0e2f1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

BIGINT = sa.BigInteger().with_variant(sa.Integer(), 'sqlite')
DT = app.database.base.UTCDateTime


def _users_fk(table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f(f'fk_{table}_user_id_users'), ondelete='CASCADE')


def upgrade() -> None:
    op.create_table('timetable_entries',
    sa.Column('id', BIGINT, autoincrement=True, nullable=False),
    sa.Column('user_id', BIGINT, nullable=False),
    sa.Column('weekday', sa.Integer(), nullable=False),
    sa.Column('starts', sa.String(length=5), nullable=False),
    sa.Column('ends', sa.String(length=5), nullable=False),
    sa.Column('subject', sa.String(length=80), nullable=False),
    sa.Column('kind', sa.String(length=12), nullable=False),
    sa.Column('room', sa.String(length=40), nullable=False),
    sa.Column('teacher', sa.String(length=80), nullable=False),
    sa.Column('parity', sa.String(length=4), nullable=False),
    sa.Column('last_reminded', sa.String(length=10), nullable=True),
    sa.Column('created_at', DT(), nullable=False),
    _users_fk('timetable_entries'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_timetable_entries'))
    )
    op.create_index(op.f('ix_timetable_entries_user_id'), 'timetable_entries', ['user_id'], unique=False)
    op.create_index('ix_timetable_entries_weekday_starts', 'timetable_entries', ['weekday', 'starts'], unique=False)

    op.create_table('planner_tasks',
    sa.Column('id', BIGINT, autoincrement=True, nullable=False),
    sa.Column('user_id', BIGINT, nullable=False),
    sa.Column('title', sa.String(length=120), nullable=False),
    sa.Column('subject', sa.String(length=80), nullable=False),
    sa.Column('kind', sa.String(length=12), nullable=False),
    sa.Column('note', sa.Text(), nullable=False),
    sa.Column('due_at', DT(), nullable=False),
    sa.Column('done', sa.Boolean(), nullable=False),
    sa.Column('done_at', DT(), nullable=True),
    sa.Column('remind_stage', sa.Integer(), nullable=False),
    sa.Column('created_at', DT(), nullable=False),
    _users_fk('planner_tasks'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_planner_tasks'))
    )
    op.create_index(op.f('ix_planner_tasks_user_id'), 'planner_tasks', ['user_id'], unique=False)
    op.create_index('ix_planner_tasks_open_due', 'planner_tasks', ['done', 'due_at'], unique=False)

    op.create_table('planner_prefs',
    sa.Column('user_id', BIGINT, nullable=False),
    sa.Column('class_reminder', sa.Integer(), nullable=False),
    sa.Column('task_reminders', sa.Boolean(), nullable=False),
    sa.Column('updated_at', DT(), nullable=False),
    _users_fk('planner_prefs'),
    sa.PrimaryKeyConstraint('user_id', name=op.f('pk_planner_prefs'))
    )


def downgrade() -> None:
    op.drop_table('planner_prefs')
    op.drop_index('ix_planner_tasks_open_due', table_name='planner_tasks')
    op.drop_index(op.f('ix_planner_tasks_user_id'), table_name='planner_tasks')
    op.drop_table('planner_tasks')
    op.drop_index('ix_timetable_entries_weekday_starts', table_name='timetable_entries')
    op.drop_index(op.f('ix_timetable_entries_user_id'), table_name='timetable_entries')
    op.drop_table('timetable_entries')
