"""v23: attendance marks (planner) and the absence warning limit - a new table and one defaulted
column, no data is changed

Revision ID: a7d9e1f3b5c4
Revises: f6c8d0e2a4b3
Create Date: 2026-12-14 12:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

import app.database.base


revision: str = 'a7d9e1f3b5c4'
down_revision: Union[str, None] = 'f6c8d0e2a4b3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

BIGINT = sa.BigInteger().with_variant(sa.Integer(), 'sqlite')
DT = app.database.base.UTCDateTime


def upgrade() -> None:
    op.create_table('attendance_marks',
    sa.Column('id', BIGINT, autoincrement=True, nullable=False),
    sa.Column('user_id', BIGINT, nullable=False),
    sa.Column('subject', sa.String(length=80), nullable=False),
    sa.Column('day', sa.String(length=10), nullable=False),
    sa.Column('starts', sa.String(length=5), nullable=False),
    sa.Column('status', sa.String(length=8), nullable=False),
    sa.Column('created_at', DT(), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_attendance_marks_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_attendance_marks')),
    sa.UniqueConstraint('user_id', 'day', 'starts', 'subject', name='uq_attendance_slot'),
    )
    op.create_index(op.f('ix_attendance_marks_user_id'), 'attendance_marks', ['user_id'], unique=False)
    # plain ADD COLUMN (no table copy): every planner_prefs row stays as it is
    op.add_column('planner_prefs', sa.Column('absence_limit', sa.Integer(), server_default='25', nullable=False))


def downgrade() -> None:
    with op.batch_alter_table('planner_prefs') as batch:
        batch.drop_column('absence_limit')
    op.drop_index(op.f('ix_attendance_marks_user_id'), table_name='attendance_marks')
    op.drop_table('attendance_marks')
