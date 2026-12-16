"""v24 audit: an optional "Open the app" button under admin broadcasts - one new column with a
default, no data is changed

Revision ID: d0a2b4c6e8f1
Revises: c9f1a3b5d7e6
Create Date: 2026-12-15 19:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'd0a2b4c6e8f1'
down_revision: Union[str, None] = 'c9f1a3b5d7e6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # plain ADD COLUMN (no table copy): every broadcast row stays as it is
    op.add_column('broadcasts', sa.Column('button', sa.String(length=16), nullable=False, server_default=''))


def downgrade() -> None:
    with op.batch_alter_table('broadcasts') as batch:
        batch.drop_column('button')
