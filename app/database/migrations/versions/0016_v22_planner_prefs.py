"""v22.1: planner (study-week parity, morning message, share code) and lost & found (place, date,
photo) - new nullable / defaulted columns only, no data is changed

Revision ID: f6c8d0e2a4b3
Revises: e5b7c9d1f3a2
Create Date: 2026-12-13 20:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'f6c8d0e2a4b3'
down_revision: Union[str, None] = 'e5b7c9d1f3a2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('planner_prefs') as batch:
        batch.add_column(sa.Column('week_flip', sa.Boolean(), server_default='0', nullable=False))
        batch.add_column(sa.Column('morning_digest', sa.Boolean(), server_default='1', nullable=False))
        batch.add_column(sa.Column('digest_sent', sa.String(length=10), nullable=True))
        batch.add_column(sa.Column('share_code', sa.String(length=12), nullable=True))
        batch.create_unique_constraint(batch.f('uq_planner_prefs_share_code'), ['share_code'])
    # plain ADD COLUMN (no table copy): market listings keep every row as it is
    op.add_column('market_listings', sa.Column('place', sa.String(length=80), server_default='', nullable=False))
    op.add_column('market_listings', sa.Column('happened_on', sa.String(length=10), nullable=True))
    op.add_column('market_listings', sa.Column('photo', sa.String(length=64), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('market_listings') as batch:
        batch.drop_column('photo')
        batch.drop_column('happened_on')
        batch.drop_column('place')
    with op.batch_alter_table('planner_prefs') as batch:
        batch.drop_constraint(batch.f('uq_planner_prefs_share_code'), type_='unique')
        batch.drop_column('share_code')
        batch.drop_column('digest_sent')
        batch.drop_column('morning_digest')
        batch.drop_column('week_flip')
