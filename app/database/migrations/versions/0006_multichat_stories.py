"""phase6: several chats at once, open search, profile photos, stories, welcome Premium

Revision ID: b3f61a7d2e06
Revises: 9e4a2b6c3d05
Create Date: 2026-12-06 18:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import app.database.base


revision: str = 'b3f61a7d2e06'
down_revision: Union[str, None] = '9e4a2b6c3d05'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

BIGINT = sa.BigInteger().with_variant(sa.Integer(), 'sqlite')
ACTIVE = sa.text("status = 'active'")


def upgrade() -> None:
    # A user may now have several active chats: the "one active chat per user" indexes go away.
    op.drop_index('uq_active_match_user_a', table_name='anonymous_matches', postgresql_where=ACTIVE, sqlite_where=ACTIVE)
    op.drop_index('uq_active_match_user_b', table_name='anonymous_matches', postgresql_where=ACTIVE, sqlite_where=ACTIVE)
    with op.batch_alter_table('anonymous_matches') as batch:
        batch.add_column(sa.Column('last_message_at', app.database.base.UTCDateTime(), nullable=True))
        batch.add_column(sa.Column('origin', sa.String(length=16), nullable=False, server_default='queue'))
    op.create_index('ix_anonymous_matches_user_a_status', 'anonymous_matches', ['user_a_id', 'status'], unique=False)
    op.create_index('ix_anonymous_matches_user_b_status', 'anonymous_matches', ['user_b_id', 'status'], unique=False)

    with op.batch_alter_table('user_profiles') as batch:
        batch.add_column(sa.Column('photo', sa.String(length=64), nullable=True))
        batch.add_column(sa.Column('open_chats', sa.Boolean(), nullable=False, server_default=sa.true()))
    with op.batch_alter_table('users') as batch:
        batch.add_column(sa.Column('premium_notice_at', app.database.base.UTCDateTime(), nullable=True))

    op.create_table('stories',
    sa.Column('id', BIGINT, autoincrement=True, nullable=False),
    sa.Column('user_id', BIGINT, nullable=False),
    sa.Column('file', sa.String(length=64), nullable=False),
    sa.Column('caption', sa.String(length=200), nullable=False, server_default=''),
    sa.Column('views', sa.Integer(), nullable=False, server_default='0'),
    sa.Column('likes', sa.Integer(), nullable=False, server_default='0'),
    sa.Column('reports', sa.Integer(), nullable=False, server_default='0'),
    sa.Column('hidden', sa.Boolean(), nullable=False, server_default=sa.false()),
    sa.Column('created_at', app.database.base.UTCDateTime(), nullable=False),
    sa.Column('expires_at', app.database.base.UTCDateTime(), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_stories_expires_at', 'stories', ['expires_at'], unique=False)
    op.create_index('ix_stories_user_expires', 'stories', ['user_id', 'expires_at'], unique=False)
    op.create_table('story_views',
    sa.Column('id', BIGINT, autoincrement=True, nullable=False),
    sa.Column('story_id', BIGINT, nullable=False),
    sa.Column('viewer_id', BIGINT, nullable=False),
    sa.Column('liked', sa.Boolean(), nullable=False, server_default=sa.false()),
    sa.Column('reported', sa.Boolean(), nullable=False, server_default=sa.false()),
    sa.Column('created_at', app.database.base.UTCDateTime(), nullable=False),
    sa.ForeignKeyConstraint(['story_id'], ['stories.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['viewer_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('story_id', 'viewer_id')
    )
    op.create_index('ix_story_views_story', 'story_views', ['story_id', 'created_at'], unique=False)
    op.create_table('welcome_grants',
    sa.Column('id', BIGINT, autoincrement=True, nullable=False),
    sa.Column('key', sa.String(length=64), nullable=False),
    sa.Column('created_at', app.database.base.UTCDateTime(), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('key')
    )


def downgrade() -> None:
    op.drop_table('welcome_grants')
    op.drop_index('ix_story_views_story', table_name='story_views')
    op.drop_table('story_views')
    op.drop_index('ix_stories_user_expires', table_name='stories')
    op.drop_index('ix_stories_expires_at', table_name='stories')
    op.drop_table('stories')
    with op.batch_alter_table('users') as batch:
        batch.drop_column('premium_notice_at')
    with op.batch_alter_table('user_profiles') as batch:
        batch.drop_column('open_chats')
        batch.drop_column('photo')
    op.drop_index('ix_anonymous_matches_user_b_status', table_name='anonymous_matches')
    op.drop_index('ix_anonymous_matches_user_a_status', table_name='anonymous_matches')
    # Back to one chat per person: end every extra active chat first.
    op.execute(
        "UPDATE anonymous_matches SET status = 'ended', end_reason = 'restart' WHERE status = 'active'"
    )
    with op.batch_alter_table('anonymous_matches') as batch:
        batch.drop_column('origin')
        batch.drop_column('last_message_at')
    op.create_index('uq_active_match_user_a', 'anonymous_matches', ['user_a_id'], unique=True, postgresql_where=ACTIVE, sqlite_where=ACTIVE)
    op.create_index('uq_active_match_user_b', 'anonymous_matches', ['user_b_id'], unique=True, postgresql_where=ACTIVE, sqlite_where=ACTIVE)
