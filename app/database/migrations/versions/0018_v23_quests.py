"""v23: bonus quests (subscribe / follow / story) with rewards and the daily reminder - new
tables only, no data is changed

Revision ID: b8e0f2a4c6d5
Revises: a7d9e1f3b5c4
Create Date: 2026-12-14 15:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

import app.database.base


revision: str = 'b8e0f2a4c6d5'
down_revision: Union[str, None] = 'a7d9e1f3b5c4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

BIGINT = sa.BigInteger().with_variant(sa.Integer(), 'sqlite')
DT = app.database.base.UTCDateTime


def upgrade() -> None:
    op.create_table('quests',
    sa.Column('id', BIGINT, autoincrement=True, nullable=False),
    sa.Column('kind', sa.String(length=12), nullable=False),
    sa.Column('verify', sa.String(length=8), nullable=False),
    sa.Column('title', sa.String(length=120), nullable=False),
    sa.Column('description', sa.Text(), nullable=False),
    sa.Column('url', sa.String(length=300), nullable=False),
    sa.Column('chat', sa.String(length=64), nullable=False),
    sa.Column('reward_points', sa.Integer(), nullable=False),
    sa.Column('reward_premium_days', sa.Integer(), nullable=False),
    sa.Column('reward_gift', sa.String(length=16), nullable=False),
    sa.Column('active', sa.Boolean(), nullable=False),
    sa.Column('sort', sa.Integer(), nullable=False),
    sa.Column('ends_at', DT(), nullable=True),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('created_at', DT(), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_quests')),
    )
    op.create_table('quest_claims',
    sa.Column('id', BIGINT, autoincrement=True, nullable=False),
    sa.Column('quest_id', BIGINT, nullable=False),
    sa.Column('user_id', BIGINT, nullable=False),
    sa.Column('status', sa.String(length=10), nullable=False),
    sa.Column('proof', sa.String(length=64), nullable=True),
    sa.Column('note', sa.String(length=300), nullable=False),
    sa.Column('created_at', DT(), nullable=False),
    sa.Column('reviewed_at', DT(), nullable=True),
    sa.Column('reviewed_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['quest_id'], ['quests.id'], name=op.f('fk_quest_claims_quest_id_quests'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_quest_claims_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_quest_claims')),
    sa.UniqueConstraint('quest_id', 'user_id', name='uq_quest_claim'),
    )
    op.create_index(op.f('ix_quest_claims_quest_id'), 'quest_claims', ['quest_id'], unique=False)
    op.create_index(op.f('ix_quest_claims_user_id'), 'quest_claims', ['user_id'], unique=False)
    op.create_table('quest_reminders',
    sa.Column('user_id', BIGINT, nullable=False),
    sa.Column('last_day', sa.String(length=10), nullable=True),
    sa.Column('muted', sa.Boolean(), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_quest_reminders_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('user_id', name=op.f('pk_quest_reminders')),
    )


def downgrade() -> None:
    op.drop_table('quest_reminders')
    op.drop_index(op.f('ix_quest_claims_user_id'), table_name='quest_claims')
    op.drop_index(op.f('ix_quest_claims_quest_id'), table_name='quest_claims')
    op.drop_table('quest_claims')
    op.drop_table('quests')
