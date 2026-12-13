"""v17 paid tiers, shop items (sticker packs, boosts, spins) and points stakes on chat games

Revision ID: c9f3a5b7d2e4
Revises: b8e2f4a6c1d3
Create Date: 2026-12-11 12:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import app.database.base


revision: str = 'c9f3a5b7d2e4'
down_revision: Union[str, None] = 'b8e2f4a6c1d3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

BIGINT = sa.BigInteger().with_variant(sa.Integer(), 'sqlite')
DT = app.database.base.UTCDateTime


def upgrade() -> None:
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.add_column(sa.Column('tier', sa.String(length=16), nullable=True))
        batch_op.add_column(sa.Column('boost_credits', sa.Integer(), server_default='0', nullable=False))
        batch_op.add_column(sa.Column('spin_credits', sa.Integer(), server_default='0', nullable=False))

    op.create_table('user_items',
    sa.Column('id', BIGINT, autoincrement=True, nullable=False),
    sa.Column('user_id', BIGINT, nullable=False),
    sa.Column('kind', sa.String(length=16), nullable=False),
    sa.Column('code', sa.String(length=32), nullable=False),
    sa.Column('payment_id', BIGINT, nullable=True),
    sa.Column('created_at', DT(), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_user_items_user_id_users'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['payment_id'], ['payments.id'], name=op.f('fk_user_items_payment_id_payments'), ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_user_items')),
    sa.UniqueConstraint('user_id', 'kind', 'code', name=op.f('uq_user_items_user_id')),
    )
    op.create_index('ix_user_items_user', 'user_items', ['user_id'], unique=False)

    op.create_table('game_stakes',
    sa.Column('id', BIGINT, autoincrement=True, nullable=False),
    sa.Column('event_id', sa.BigInteger(), nullable=False),
    sa.Column('match_id', sa.BigInteger(), nullable=False),
    sa.Column('game', sa.String(length=16), nullable=False),
    sa.Column('starter_id', BIGINT, nullable=True),
    sa.Column('partner_id', BIGINT, nullable=True),
    sa.Column('amount', sa.Integer(), nullable=False),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('winner_id', sa.BigInteger(), nullable=True),
    sa.Column('created_at', DT(), nullable=False),
    sa.Column('settled_at', DT(), nullable=True),
    sa.ForeignKeyConstraint(['starter_id'], ['users.id'], name=op.f('fk_game_stakes_starter_id_users'), ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['partner_id'], ['users.id'], name=op.f('fk_game_stakes_partner_id_users'), ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_game_stakes')),
    sa.UniqueConstraint('event_id', name=op.f('uq_game_stakes_event_id')),
    )
    op.create_index(op.f('ix_game_stakes_match_id'), 'game_stakes', ['match_id'], unique=False)
    op.create_index(op.f('ix_game_stakes_status'), 'game_stakes', ['status'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_game_stakes_status'), table_name='game_stakes')
    op.drop_index(op.f('ix_game_stakes_match_id'), table_name='game_stakes')
    op.drop_table('game_stakes')
    op.drop_index('ix_user_items_user', table_name='user_items')
    op.drop_table('user_items')
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.drop_column('spin_credits')
        batch_op.drop_column('boost_credits')
        batch_op.drop_column('tier')
