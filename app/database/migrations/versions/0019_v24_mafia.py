"""v24: the Mafia game (games + players) and "gift to everyone" runs - new tables only, no data
is changed

Revision ID: c9f1a3b5d7e6
Revises: b8e0f2a4c6d5
Create Date: 2026-12-15 12:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

import app.database.base


revision: str = 'c9f1a3b5d7e6'
down_revision: Union[str, None] = 'b8e0f2a4c6d5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

BIGINT = sa.BigInteger().with_variant(sa.Integer(), 'sqlite')
DT = app.database.base.UTCDateTime


def upgrade() -> None:
    op.create_table('mafia_games',
    sa.Column('id', BIGINT, autoincrement=True, nullable=False),
    sa.Column('status', sa.String(length=10), nullable=False),
    sa.Column('chat_id', sa.BigInteger(), nullable=True),
    sa.Column('title', sa.String(length=80), nullable=False),
    sa.Column('winner', sa.String(length=8), nullable=False),
    sa.Column('reward_points', sa.Integer(), nullable=False),
    sa.Column('reward_premium_days', sa.Integer(), nullable=False),
    sa.Column('reward_gift', sa.String(length=16), nullable=False),
    sa.Column('play_points', sa.Integer(), nullable=False),
    sa.Column('max_players', sa.Integer(), nullable=False),
    sa.Column('night_seconds', sa.Integer(), nullable=False),
    sa.Column('day_seconds', sa.Integer(), nullable=False),
    sa.Column('vote_seconds', sa.Integer(), nullable=False),
    sa.Column('rounds', sa.Integer(), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('created_at', DT(), nullable=False),
    sa.Column('started_at', DT(), nullable=True),
    sa.Column('ended_at', DT(), nullable=True),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_mafia_games')),
    )
    op.create_index(op.f('ix_mafia_games_status'), 'mafia_games', ['status'], unique=False)
    op.create_index(op.f('ix_mafia_games_chat_id'), 'mafia_games', ['chat_id'], unique=False)
    op.create_table('mafia_players',
    sa.Column('id', BIGINT, autoincrement=True, nullable=False),
    sa.Column('game_id', BIGINT, nullable=False),
    sa.Column('user_id', BIGINT, nullable=False),
    sa.Column('seat', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=40), nullable=False),
    sa.Column('role', sa.String(length=10), nullable=False),
    sa.Column('alive', sa.Boolean(), nullable=False),
    sa.Column('kicked', sa.Boolean(), nullable=False),
    sa.Column('won', sa.Boolean(), nullable=False),
    sa.Column('joined_at', DT(), nullable=False),
    sa.ForeignKeyConstraint(['game_id'], ['mafia_games.id'], name=op.f('fk_mafia_players_game_id_mafia_games'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_mafia_players_user_id_users'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_mafia_players')),
    sa.UniqueConstraint('game_id', 'user_id', name='uq_mafia_player'),
    )
    op.create_index(op.f('ix_mafia_players_game_id'), 'mafia_players', ['game_id'], unique=False)
    op.create_index(op.f('ix_mafia_players_user_id'), 'mafia_players', ['user_id'], unique=False)
    op.create_table('mass_gifts',
    sa.Column('id', BIGINT, autoincrement=True, nullable=False),
    sa.Column('segment', sa.String(length=16), nullable=False),
    sa.Column('days', sa.Integer(), nullable=False),
    sa.Column('points', sa.Integer(), nullable=False),
    sa.Column('notify', sa.Boolean(), nullable=False),
    sa.Column('status', sa.String(length=12), nullable=False),
    sa.Column('total', sa.Integer(), nullable=False),
    sa.Column('done', sa.Integer(), nullable=False),
    sa.Column('last_user_id', sa.Integer(), nullable=False),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('created_at', DT(), nullable=False),
    sa.Column('finished_at', DT(), nullable=True),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_mass_gifts')),
    )


def downgrade() -> None:
    op.drop_table('mass_gifts')
    op.drop_index(op.f('ix_mafia_players_user_id'), table_name='mafia_players')
    op.drop_index(op.f('ix_mafia_players_game_id'), table_name='mafia_players')
    op.drop_table('mafia_players')
    op.drop_index(op.f('ix_mafia_games_chat_id'), table_name='mafia_games')
    op.drop_index(op.f('ix_mafia_games_status'), table_name='mafia_games')
    op.drop_table('mafia_games')
