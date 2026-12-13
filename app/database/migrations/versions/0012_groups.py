"""v10.5 group chats (2-4 friends) and "delete for me" in chat history

Revision ID: b8e2f4a6c1d3
Revises: a7d3e1f9c2b4
Create Date: 2026-12-09 18:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import app.database.base


revision: str = 'b8e2f4a6c1d3'
down_revision: Union[str, None] = 'a7d3e1f9c2b4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

BIGINT = sa.BigInteger().with_variant(sa.Integer(), 'sqlite')
DT = app.database.base.UTCDateTime


def upgrade() -> None:
    op.create_table('chat_groups',
    sa.Column('id', BIGINT, autoincrement=True, nullable=False),
    sa.Column('title', sa.String(length=40), nullable=False),
    sa.Column('emoji', sa.String(length=8), nullable=False),
    sa.Column('owner_id', BIGINT, nullable=True),
    sa.Column('created_at', DT(), nullable=False),
    sa.Column('last_message_at', DT(), nullable=True),
    sa.ForeignKeyConstraint(['owner_id'], ['users.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id'),
    )
    op.create_table('chat_group_members',
    sa.Column('id', BIGINT, autoincrement=True, nullable=False),
    sa.Column('group_id', BIGINT, nullable=False),
    sa.Column('user_id', BIGINT, nullable=False),
    sa.Column('joined_at', DT(), nullable=False),
    sa.Column('last_read_id', sa.BigInteger(), server_default='0', nullable=False),
    sa.ForeignKeyConstraint(['group_id'], ['chat_groups.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('group_id', 'user_id', name='uq_group_member'),
    )
    op.create_index('ix_chat_group_members_user', 'chat_group_members', ['user_id'], unique=False)
    op.create_table('group_messages',
    sa.Column('id', BIGINT, autoincrement=False, nullable=False),
    sa.Column('group_id', BIGINT, nullable=False),
    sa.Column('sender_id', BIGINT, nullable=True),
    sa.Column('kind', sa.String(length=8), nullable=False),
    sa.Column('text', sa.Text(), nullable=False),
    sa.Column('media', sa.String(length=64), nullable=True),
    sa.Column('duration', sa.Float(), nullable=True),
    sa.Column('reply', sa.Text(), nullable=True),
    sa.Column('created_at', DT(), nullable=False),
    sa.ForeignKeyConstraint(['group_id'], ['chat_groups.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['sender_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_group_messages_group', 'group_messages', ['group_id', 'id'], unique=False)
    op.create_index('ix_group_messages_created', 'group_messages', ['created_at'], unique=False)
    with op.batch_alter_table('chat_messages', schema=None) as batch_op:
        batch_op.add_column(sa.Column('hidden_for', sa.String(length=64), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('chat_messages', schema=None) as batch_op:
        batch_op.drop_column('hidden_for')
    op.drop_index('ix_group_messages_created', table_name='group_messages')
    op.drop_index('ix_group_messages_group', table_name='group_messages')
    op.drop_table('group_messages')
    op.drop_index('ix_chat_group_members_user', table_name='chat_group_members')
    op.drop_table('chat_group_members')
    op.drop_table('chat_groups')
