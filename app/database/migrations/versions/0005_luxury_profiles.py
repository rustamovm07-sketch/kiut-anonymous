"""phase5: luxury profiles (mood, status, goals, covers, frames, boosts), views, gifts, notes, spins

Revision ID: 9e4a2b6c3d05
Revises: 7c1d4e8f2b04
Create Date: 2026-12-06 13:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import app.database.base


revision: str = '9e4a2b6c3d05'
down_revision: Union[str, None] = '7c1d4e8f2b04'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

BIGINT = sa.BigInteger().with_variant(sa.Integer(), 'sqlite')


def upgrade() -> None:
    with op.batch_alter_table('user_profiles') as batch:
        batch.add_column(sa.Column('mood', sa.String(length=16), nullable=True))
        batch.add_column(sa.Column('status', sa.String(length=40), nullable=False, server_default=''))
        batch.add_column(sa.Column('looking_for', sa.String(length=60), nullable=False, server_default=''))
        batch.add_column(sa.Column('cover', sa.String(length=16), nullable=False, server_default='classic'))
        batch.add_column(sa.Column('frame', sa.String(length=16), nullable=False, server_default='none'))
        batch.add_column(sa.Column('name_glow', sa.Boolean(), nullable=False, server_default=sa.false()))
        batch.add_column(sa.Column('boost_until', app.database.base.UTCDateTime(), nullable=True))
        batch.add_column(sa.Column('views', sa.Integer(), nullable=False, server_default='0'))
    with op.batch_alter_table('daily_usage') as batch:
        batch.add_column(sa.Column('spins', sa.Integer(), nullable=False, server_default='0'))

    op.create_table('profile_views',
    sa.Column('id', BIGINT, autoincrement=True, nullable=False),
    sa.Column('viewer_id', BIGINT, nullable=False),
    sa.Column('viewed_id', BIGINT, nullable=False),
    sa.Column('day', sa.Date(), nullable=False),
    sa.Column('created_at', app.database.base.UTCDateTime(), nullable=False),
    sa.ForeignKeyConstraint(['viewer_id'], ['users.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['viewed_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('viewer_id', 'viewed_id', 'day')
    )
    op.create_index('ix_profile_views_viewed', 'profile_views', ['viewed_id', 'created_at'], unique=False)
    op.create_table('gifts',
    sa.Column('id', BIGINT, autoincrement=True, nullable=False),
    sa.Column('from_id', BIGINT, nullable=True),
    sa.Column('to_id', BIGINT, nullable=False),
    sa.Column('gift', sa.String(length=16), nullable=False),
    sa.Column('anonymous', sa.Boolean(), nullable=False, server_default=sa.false()),
    sa.Column('created_at', app.database.base.UTCDateTime(), nullable=False),
    sa.ForeignKeyConstraint(['from_id'], ['users.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['to_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_gifts_to_id', 'gifts', ['to_id'], unique=False)
    op.create_table('person_notes',
    sa.Column('id', BIGINT, autoincrement=True, nullable=False),
    sa.Column('owner_id', BIGINT, nullable=False),
    sa.Column('person_id', BIGINT, nullable=False),
    sa.Column('text', sa.String(length=200), nullable=False, server_default=''),
    sa.Column('updated_at', app.database.base.UTCDateTime(), nullable=False),
    sa.ForeignKeyConstraint(['owner_id'], ['users.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['person_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('owner_id', 'person_id')
    )


def downgrade() -> None:
    op.drop_table('person_notes')
    op.drop_index('ix_gifts_to_id', table_name='gifts')
    op.drop_table('gifts')
    op.drop_index('ix_profile_views_viewed', table_name='profile_views')
    op.drop_table('profile_views')
    with op.batch_alter_table('daily_usage') as batch:
        batch.drop_column('spins')
    with op.batch_alter_table('user_profiles') as batch:
        for name in ('views', 'boost_until', 'name_glow', 'frame', 'cover', 'looking_for', 'status', 'mood'):
            batch.drop_column(name)
