"""phase4: open chat profiles, friends, chat ratings, daily usage limits

Revision ID: 7c1d4e8f2b04
Revises: 5b7e2c9d1a03
Create Date: 2026-12-06 20:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import app.database.base


revision: str = '7c1d4e8f2b04'
down_revision: Union[str, None] = '5b7e2c9d1a03'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

BIGINT = sa.BigInteger().with_variant(sa.Integer(), 'sqlite')


def upgrade() -> None:
    op.create_table('user_profiles',
    sa.Column('user_id', BIGINT, nullable=False),
    sa.Column('nickname', sa.String(length=24), nullable=False, server_default=''),
    sa.Column('avatar', sa.String(length=16), nullable=False, server_default='mask'),
    sa.Column('color', sa.String(length=16), nullable=False, server_default='violet'),
    sa.Column('gender', sa.String(length=1), nullable=True),
    sa.Column('course', sa.SmallInteger(), nullable=True),
    sa.Column('faculty', sa.String(length=32), nullable=True),
    sa.Column('bio', sa.String(length=160), nullable=False, server_default=''),
    sa.Column('interests', sa.String(length=200), nullable=False, server_default=''),
    sa.Column('visible_online', sa.Boolean(), server_default=sa.true(), nullable=False),
    sa.Column('notify_searches', sa.Boolean(), server_default=sa.false(), nullable=False),
    sa.Column('incognito', sa.Boolean(), server_default=sa.false(), nullable=False),
    sa.Column('rating_up', sa.Integer(), server_default='0', nullable=False),
    sa.Column('rating_down', sa.Integer(), server_default='0', nullable=False),
    sa.Column('updated_at', app.database.base.UTCDateTime(), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('user_id')
    )
    op.create_table('friend_likes',
    sa.Column('id', BIGINT, autoincrement=True, nullable=False),
    sa.Column('from_id', BIGINT, nullable=False),
    sa.Column('to_id', BIGINT, nullable=False),
    sa.Column('created_at', app.database.base.UTCDateTime(), nullable=False),
    sa.ForeignKeyConstraint(['from_id'], ['users.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['to_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('from_id', 'to_id')
    )
    op.create_index('ix_friend_likes_to_id', 'friend_likes', ['to_id'], unique=False)
    op.create_table('chat_ratings',
    sa.Column('id', BIGINT, autoincrement=True, nullable=False),
    sa.Column('match_id', BIGINT, nullable=False),
    sa.Column('rater_id', BIGINT, nullable=False),
    sa.Column('rated_id', BIGINT, nullable=True),
    sa.Column('value', sa.SmallInteger(), nullable=False),
    sa.Column('created_at', app.database.base.UTCDateTime(), nullable=False),
    sa.ForeignKeyConstraint(['match_id'], ['anonymous_matches.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['rater_id'], ['users.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['rated_id'], ['users.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('match_id', 'rater_id')
    )
    op.create_index('ix_chat_ratings_rated_id', 'chat_ratings', ['rated_id'], unique=False)
    op.create_table('daily_usage',
    sa.Column('id', BIGINT, autoincrement=True, nullable=False),
    sa.Column('user_id', BIGINT, nullable=False),
    sa.Column('day', sa.Date(), nullable=False),
    sa.Column('searches', sa.Integer(), server_default='0', nullable=False),
    sa.Column('invites', sa.Integer(), server_default='0', nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('user_id', 'day')
    )
    op.create_index('ix_daily_usage_day', 'daily_usage', ['day'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_daily_usage_day', table_name='daily_usage')
    op.drop_table('daily_usage')
    op.drop_index('ix_chat_ratings_rated_id', table_name='chat_ratings')
    op.drop_table('chat_ratings')
    op.drop_index('ix_friend_likes_to_id', table_name='friend_likes')
    op.drop_table('friend_likes')
    op.drop_table('user_profiles')
