"""phase9 comment replies: post_comments.reply_to_id

Revision ID: f1a2b3c4d5e6
Revises: e9c4a7b2d1f0
Create Date: 2026-12-07 23:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'f1a2b3c4d5e6'
down_revision: Union[str, None] = 'e9c4a7b2d1f0'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # A nullable column: SQLite adds it in place, existing comments are untouched.
    op.add_column('post_comments', sa.Column('reply_to_id', sa.BigInteger(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('post_comments') as batch:
        batch.drop_column('reply_to_id')
