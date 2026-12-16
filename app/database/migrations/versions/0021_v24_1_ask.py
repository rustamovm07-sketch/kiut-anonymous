"""v24.1: anonymous questions (personal links, questions, blocks) - new tables only, no data is
changed

Revision ID: e1b3c5d7f9a2
Revises: d0a2b4c6e8f1
Create Date: 2026-12-15 20:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

import app.database.base


revision: str = 'e1b3c5d7f9a2'
down_revision: Union[str, None] = 'd0a2b4c6e8f1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

BIGINT = sa.BigInteger().with_variant(sa.Integer(), 'sqlite')
DT = app.database.base.UTCDateTime


def upgrade() -> None:
    op.create_table('ask_links',
    sa.Column('user_id', BIGINT, nullable=False),
    sa.Column('token', sa.String(length=16), nullable=False),
    sa.Column('enabled', sa.Boolean(), nullable=False),
    sa.Column('received', sa.Integer(), nullable=False),
    sa.Column('joined', sa.Integer(), nullable=False),
    sa.Column('created_at', DT(), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_ask_links_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('user_id', name=op.f('pk_ask_links')),
    )
    op.create_index(op.f('ix_ask_links_token'), 'ask_links', ['token'], unique=True)
    op.create_table('ask_messages',
    sa.Column('id', BIGINT, autoincrement=True, nullable=False),
    sa.Column('owner_id', BIGINT, nullable=False),
    sa.Column('sender_id', BIGINT, nullable=True),
    sa.Column('text', sa.String(length=500), nullable=False),
    sa.Column('answer', sa.String(length=500), nullable=False),
    sa.Column('status', sa.String(length=10), nullable=False),
    sa.Column('reported', sa.Boolean(), nullable=False),
    sa.Column('created_at', DT(), nullable=False),
    sa.Column('answered_at', DT(), nullable=True),
    sa.ForeignKeyConstraint(['owner_id'], ['users.id'], name=op.f('fk_ask_messages_owner_id_users'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['sender_id'], ['users.id'], name=op.f('fk_ask_messages_sender_id_users'), ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_ask_messages')),
    )
    op.create_index(op.f('ix_ask_messages_owner_id'), 'ask_messages', ['owner_id'], unique=False)
    op.create_index(op.f('ix_ask_messages_sender_id'), 'ask_messages', ['sender_id'], unique=False)
    op.create_index(op.f('ix_ask_messages_status'), 'ask_messages', ['status'], unique=False)
    op.create_index(op.f('ix_ask_messages_created_at'), 'ask_messages', ['created_at'], unique=False)
    op.create_table('ask_blocks',
    sa.Column('owner_id', BIGINT, nullable=False),
    sa.Column('sender_id', BIGINT, nullable=False),
    sa.Column('created_at', DT(), nullable=False),
    sa.ForeignKeyConstraint(['owner_id'], ['users.id'], name=op.f('fk_ask_blocks_owner_id_users'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['sender_id'], ['users.id'], name=op.f('fk_ask_blocks_sender_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('owner_id', 'sender_id', name=op.f('pk_ask_blocks')),
    )


def downgrade() -> None:
    op.drop_table('ask_blocks')
    op.drop_index(op.f('ix_ask_messages_created_at'), table_name='ask_messages')
    op.drop_index(op.f('ix_ask_messages_status'), table_name='ask_messages')
    op.drop_index(op.f('ix_ask_messages_sender_id'), table_name='ask_messages')
    op.drop_index(op.f('ix_ask_messages_owner_id'), table_name='ask_messages')
    op.drop_table('ask_messages')
    op.drop_index(op.f('ix_ask_links_token'), table_name='ask_links')
    op.drop_table('ask_links')
