"""phase8 growth: chat streaks, invite milestones, groups, inline polls, channel posts

Revision ID: d8b1e5c3a9f2
Revises: c7a2d9e41f07
Create Date: 2026-12-07 18:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import app.database.base


revision: str = 'd8b1e5c3a9f2'
down_revision: Union[str, None] = 'c7a2d9e41f07'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

BIGINT = sa.BigInteger().with_variant(sa.Integer(), 'sqlite')
DT = app.database.base.UTCDateTime


def upgrade() -> None:
    # Only new tables: nothing existing is rebuilt or changed.
    op.create_table('chat_streaks',
    sa.Column('id', BIGINT, autoincrement=True, nullable=False),
    sa.Column('user_low_id', BIGINT, nullable=False),
    sa.Column('user_high_id', BIGINT, nullable=False),
    sa.Column('streak', sa.Integer(), server_default='0', nullable=False),
    sa.Column('best', sa.Integer(), server_default='0', nullable=False),
    sa.Column('last_day', sa.Date(), nullable=True),
    sa.Column('day', sa.Date(), nullable=True),
    sa.Column('low_wrote', sa.Boolean(), server_default=sa.false(), nullable=False),
    sa.Column('high_wrote', sa.Boolean(), server_default=sa.false(), nullable=False),
    sa.Column('reminded_day', sa.Date(), nullable=True),
    sa.Column('updated_at', DT(), nullable=False),
    sa.ForeignKeyConstraint(['user_low_id'], ['users.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_high_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('user_low_id', 'user_high_id'),
    )
    op.create_index('ix_chat_streaks_user_high_id', 'chat_streaks', ['user_high_id'], unique=False)
    op.create_index('ix_chat_streaks_last_day', 'chat_streaks', ['last_day'], unique=False)

    op.create_table('referral_rewards',
    sa.Column('id', BIGINT, autoincrement=True, nullable=False),
    sa.Column('user_id', BIGINT, nullable=False),
    sa.Column('level', sa.Integer(), nullable=False),
    sa.Column('days', sa.Integer(), nullable=False),
    sa.Column('created_at', DT(), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('user_id', 'level'),
    )
    op.create_index('ix_referral_rewards_user_id', 'referral_rewards', ['user_id'], unique=False)

    op.create_table('bot_groups',
    sa.Column('id', BIGINT, autoincrement=True, nullable=False),
    sa.Column('chat_id', sa.BigInteger(), nullable=False),
    sa.Column('token', sa.String(length=16), nullable=False),
    sa.Column('title', sa.String(length=128), server_default='', nullable=False),
    sa.Column('language', sa.String(length=2), server_default='uz', nullable=False),
    sa.Column('anon_enabled', sa.Boolean(), server_default=sa.true(), nullable=False),
    sa.Column('active', sa.Boolean(), server_default=sa.true(), nullable=False),
    sa.Column('added_by_tg', sa.BigInteger(), nullable=True),
    sa.Column('anon_count', sa.Integer(), server_default='0', nullable=False),
    sa.Column('created_at', DT(), nullable=False),
    sa.Column('updated_at', DT(), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('chat_id'),
    sa.UniqueConstraint('token'),
    )

    op.create_table('group_anon_messages',
    sa.Column('id', BIGINT, autoincrement=True, nullable=False),
    sa.Column('group_id', BIGINT, nullable=False),
    sa.Column('author_id', BIGINT, nullable=True),
    sa.Column('text', sa.Text(), nullable=False),
    sa.Column('message_id', sa.BigInteger(), nullable=True),
    sa.Column('reports', sa.Integer(), server_default='0', nullable=False),
    sa.Column('reporters', sa.Text(), server_default='', nullable=False),
    sa.Column('hidden', sa.Boolean(), server_default=sa.false(), nullable=False),
    sa.Column('created_at', DT(), nullable=False),
    sa.ForeignKeyConstraint(['group_id'], ['bot_groups.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['author_id'], ['users.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_group_anon_group_created', 'group_anon_messages', ['group_id', 'created_at'], unique=False)
    op.create_index('ix_group_anon_author_created', 'group_anon_messages', ['author_id', 'created_at'], unique=False)

    op.create_table('inline_polls',
    sa.Column('id', BIGINT, autoincrement=True, nullable=False),
    sa.Column('token', sa.String(length=16), nullable=False),
    sa.Column('creator_tg', sa.BigInteger(), nullable=False),
    sa.Column('question', sa.String(length=256), nullable=False),
    sa.Column('options', sa.Text(), nullable=False),
    sa.Column('counts', sa.Text(), server_default='[]', nullable=False),
    sa.Column('language', sa.String(length=2), server_default='uz', nullable=False),
    sa.Column('total', sa.Integer(), server_default='0', nullable=False),
    sa.Column('created_at', DT(), nullable=False),
    sa.Column('last_vote_at', DT(), nullable=True),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('token'),
    )
    op.create_index('ix_inline_polls_creator_tg', 'inline_polls', ['creator_tg'], unique=False)
    op.create_index('ix_inline_polls_created_at', 'inline_polls', ['created_at'], unique=False)

    op.create_table('inline_poll_votes',
    sa.Column('id', BIGINT, autoincrement=True, nullable=False),
    sa.Column('poll_id', BIGINT, nullable=False),
    sa.Column('voter_tg', sa.BigInteger(), nullable=False),
    sa.Column('option', sa.Integer(), nullable=False),
    sa.Column('created_at', DT(), nullable=False),
    sa.ForeignKeyConstraint(['poll_id'], ['inline_polls.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('poll_id', 'voter_tg'),
    )

    op.create_table('channel_posts',
    sa.Column('id', BIGINT, autoincrement=True, nullable=False),
    sa.Column('post_id', BIGINT, nullable=False),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('message_id', sa.BigInteger(), nullable=True),
    sa.Column('by_staff', sa.BigInteger(), nullable=True),
    sa.Column('created_at', DT(), nullable=False),
    sa.ForeignKeyConstraint(['post_id'], ['posts.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('post_id'),
    )
    op.create_index('ix_channel_posts_created_at', 'channel_posts', ['created_at'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_channel_posts_created_at', table_name='channel_posts')
    op.drop_table('channel_posts')
    op.drop_table('inline_poll_votes')
    op.drop_index('ix_inline_polls_created_at', table_name='inline_polls')
    op.drop_index('ix_inline_polls_creator_tg', table_name='inline_polls')
    op.drop_table('inline_polls')
    op.drop_index('ix_group_anon_author_created', table_name='group_anon_messages')
    op.drop_index('ix_group_anon_group_created', table_name='group_anon_messages')
    op.drop_table('group_anon_messages')
    op.drop_table('bot_groups')
    op.drop_index('ix_referral_rewards_user_id', table_name='referral_rewards')
    op.drop_table('referral_rewards')
    op.drop_index('ix_chat_streaks_last_day', table_name='chat_streaks')
    op.drop_index('ix_chat_streaks_user_high_id', table_name='chat_streaks')
    op.drop_table('chat_streaks')
