"""phase3: premium chat privacy settings, pinned posts, app config (announcement)

Revision ID: 5b7e2c9d1a03
Revises: 04d45245df02
Create Date: 2026-12-06 18:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import app.database.base


revision: str = '5b7e2c9d1a03'
down_revision: Union[str, None] = '04d45245df02'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('user_settings', schema=None) as batch_op:
        batch_op.add_column(sa.Column('hide_read', sa.Boolean(), server_default=sa.false(), nullable=False))
        batch_op.add_column(sa.Column('hide_typing', sa.Boolean(), server_default=sa.false(), nullable=False))
        batch_op.add_column(sa.Column('same_language', sa.Boolean(), server_default=sa.false(), nullable=False))
        batch_op.add_column(sa.Column('show_premium_badge', sa.Boolean(), server_default=sa.true(), nullable=False))

    with op.batch_alter_table('posts', schema=None) as batch_op:
        batch_op.add_column(sa.Column('pinned_at', app.database.base.UTCDateTime(), nullable=True))

    op.create_table('app_config',
    sa.Column('key', sa.String(length=64), nullable=False),
    sa.Column('value', sa.Text(), nullable=False),
    sa.Column('updated_at', app.database.base.UTCDateTime(), nullable=False),
    sa.PrimaryKeyConstraint('key')
    )


def downgrade() -> None:
    op.drop_table('app_config')
    with op.batch_alter_table('posts', schema=None) as batch_op:
        batch_op.drop_column('pinned_at')
    with op.batch_alter_table('user_settings', schema=None) as batch_op:
        batch_op.drop_column('show_premium_badge')
        batch_op.drop_column('same_language')
        batch_op.drop_column('hide_typing')
        batch_op.drop_column('hide_read')
