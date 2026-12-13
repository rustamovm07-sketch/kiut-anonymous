"""v10 designs: user_settings.design, user_settings.design_locked

Revision ID: a7d3e1f9c2b4
Revises: f1a2b3c4d5e6
Create Date: 2026-12-09 12:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'a7d3e1f9c2b4'
down_revision: Union[str, None] = 'f1a2b3c4d5e6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Everyone starts on the light "minimal" design (existing rows get the server default).
    with op.batch_alter_table('user_settings', schema=None) as batch_op:
        batch_op.add_column(sa.Column('design', sa.String(length=16), server_default='minimal', nullable=False))
        batch_op.add_column(sa.Column('design_locked', sa.Boolean(), server_default=sa.false(), nullable=False))


def downgrade() -> None:
    with op.batch_alter_table('user_settings', schema=None) as batch_op:
        batch_op.drop_column('design_locked')
        batch_op.drop_column('design')
