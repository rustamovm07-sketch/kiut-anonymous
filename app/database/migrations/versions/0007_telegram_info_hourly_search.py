"""phase7: public Telegram account data for admins, hourly search limit, support tickets

Revision ID: c7a2d9e41f07
Revises: b3f61a7d2e06
Create Date: 2026-12-07 12:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import app.database.base


revision: str = 'c7a2d9e41f07'
down_revision: Union[str, None] = 'b3f61a7d2e06'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

BIGINT = sa.BigInteger().with_variant(sa.Integer(), 'sqlite')


def upgrade() -> None:
    # Plain ADD COLUMN (no table rebuild): existing rows keep everything, new columns start empty.
    op.add_column('users', sa.Column('tg_first_name', sa.String(length=64), nullable=True))
    op.add_column('users', sa.Column('tg_last_name', sa.String(length=64), nullable=True))
    op.add_column('users', sa.Column('tg_language', sa.String(length=8), nullable=True))
    op.add_column('users', sa.Column('tg_premium', sa.Boolean(), nullable=True))
    op.add_column('daily_usage', sa.Column('search_hour', sa.String(length=13), nullable=True))
    op.add_column('daily_usage', sa.Column('hour_searches', sa.Integer(), nullable=False, server_default='0'))

    op.create_table('support_tickets',
    sa.Column('id', BIGINT, autoincrement=True, nullable=False),
    sa.Column('user_id', BIGINT, nullable=False),
    sa.Column('kind', sa.String(length=16), nullable=False),
    sa.Column('text', sa.Text(), nullable=False),
    sa.Column('source', sa.String(length=8), nullable=False),
    sa.Column('status', sa.String(length=12), nullable=False),
    sa.Column('answer', sa.Text(), nullable=True),
    sa.Column('answered_by', sa.BigInteger(), nullable=True),
    sa.Column('answered_at', app.database.base.UTCDateTime(), nullable=True),
    sa.Column('created_at', app.database.base.UTCDateTime(), nullable=False),
    sa.Column('updated_at', app.database.base.UTCDateTime(), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_support_tickets_user_id', 'support_tickets', ['user_id'], unique=False)
    op.create_index('ix_support_tickets_status_created', 'support_tickets', ['status', 'created_at'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_support_tickets_status_created', table_name='support_tickets')
    op.drop_index('ix_support_tickets_user_id', table_name='support_tickets')
    op.drop_table('support_tickets')
    with op.batch_alter_table('daily_usage') as batch:
        batch.drop_column('hour_searches')
        batch.drop_column('search_hour')
    with op.batch_alter_table('users') as batch:
        batch.drop_column('tg_premium')
        batch.drop_column('tg_language')
        batch.drop_column('tg_last_name')
        batch.drop_column('tg_first_name')
