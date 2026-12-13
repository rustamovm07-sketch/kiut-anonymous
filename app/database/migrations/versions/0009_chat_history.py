"""phase9 chat history: messages kept on the server for 1 day (Premium: 5 days)

Revision ID: e9c4a7b2d1f0
Revises: d8b1e5c3a9f2
Create Date: 2026-12-07 22:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import app.database.base


revision: str = 'e9c4a7b2d1f0'
down_revision: Union[str, None] = 'd8b1e5c3a9f2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

BIGINT = sa.BigInteger().with_variant(sa.Integer(), 'sqlite')
DT = app.database.base.UTCDateTime


def upgrade() -> None:
    # One new table: nothing existing is rebuilt or changed.
    op.create_table('chat_messages',
    sa.Column('id', BIGINT, autoincrement=False, nullable=False),
    sa.Column('match_id', BIGINT, nullable=False),
    sa.Column('sender_id', BIGINT, nullable=True),
    sa.Column('kind', sa.String(length=8), nullable=False),
    sa.Column('text', sa.Text(), nullable=False),
    sa.Column('media', sa.String(length=64), nullable=True),
    sa.Column('duration', sa.Float(), nullable=True),
    sa.Column('spoiler', sa.Boolean(), server_default=sa.false(), nullable=False),
    sa.Column('edited', sa.Boolean(), server_default=sa.false(), nullable=False),
    sa.Column('reply', sa.Text(), nullable=True),
    sa.Column('reactions', sa.Text(), nullable=True),
    sa.Column('created_at', DT(), nullable=False),
    sa.ForeignKeyConstraint(['match_id'], ['anonymous_matches.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['sender_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_chat_messages_match_id', 'chat_messages', ['match_id', 'id'], unique=False)
    op.create_index('ix_chat_messages_created', 'chat_messages', ['created_at'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_chat_messages_created', table_name='chat_messages')
    op.drop_index('ix_chat_messages_match_id', table_name='chat_messages')
    op.drop_table('chat_messages')
