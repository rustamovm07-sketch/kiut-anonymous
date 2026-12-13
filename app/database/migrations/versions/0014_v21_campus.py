"""v21 campus modules: Student Voice, events, student market, study hub (new tables only)

Revision ID: d4a6b8c0e2f1
Revises: c9f3a5b7d2e4
Create Date: 2026-12-13 12:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import app.database.base


revision: str = 'd4a6b8c0e2f1'
down_revision: Union[str, None] = 'c9f3a5b7d2e4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

BIGINT = sa.BigInteger().with_variant(sa.Integer(), 'sqlite')
DT = app.database.base.UTCDateTime


def _users_fk(table: str, column: str, ondelete: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint([column], ['users.id'], name=op.f(f'fk_{table}_{column}_users'), ondelete=ondelete)


def upgrade() -> None:
    op.create_table('voice_cases',
    sa.Column('id', BIGINT, autoincrement=True, nullable=False),
    sa.Column('code', sa.String(length=12), nullable=False),
    sa.Column('kind', sa.String(length=16), nullable=False),
    sa.Column('category', sa.String(length=16), nullable=False),
    sa.Column('faculty', sa.String(length=32), nullable=True),
    sa.Column('title', sa.String(length=120), nullable=False),
    sa.Column('text', sa.Text(), nullable=False),
    sa.Column('anonymous', sa.Boolean(), nullable=False),
    sa.Column('author_label', sa.String(length=64), nullable=True),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('response', sa.Text(), nullable=True),
    sa.Column('responded_at', DT(), nullable=True),
    sa.Column('closed_at', DT(), nullable=True),
    sa.Column('created_at', DT(), nullable=False),
    sa.Column('updated_at', DT(), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_voice_cases')),
    sa.UniqueConstraint('code', name=op.f('uq_voice_cases_code')),
    )
    op.create_index('ix_voice_cases_status_created', 'voice_cases', ['status', 'created_at'], unique=False)

    op.create_table('voice_case_owners',
    sa.Column('case_id', BIGINT, nullable=False),
    sa.Column('user_id', BIGINT, nullable=False),
    sa.ForeignKeyConstraint(['case_id'], ['voice_cases.id'], name=op.f('fk_voice_case_owners_case_id_voice_cases'), ondelete='CASCADE'),
    _users_fk('voice_case_owners', 'user_id', 'CASCADE'),
    sa.PrimaryKeyConstraint('case_id', name=op.f('pk_voice_case_owners')),
    )
    op.create_index(op.f('ix_voice_case_owners_user_id'), 'voice_case_owners', ['user_id'], unique=False)

    op.create_table('voice_updates',
    sa.Column('id', BIGINT, autoincrement=True, nullable=False),
    sa.Column('case_id', BIGINT, nullable=False),
    sa.Column('author', sa.String(length=8), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=True),
    sa.Column('text', sa.Text(), nullable=True),
    sa.Column('created_at', DT(), nullable=False),
    sa.ForeignKeyConstraint(['case_id'], ['voice_cases.id'], name=op.f('fk_voice_updates_case_id_voice_cases'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_voice_updates')),
    )
    op.create_index(op.f('ix_voice_updates_case_id'), 'voice_updates', ['case_id'], unique=False)

    op.create_table('campus_events',
    sa.Column('id', BIGINT, autoincrement=True, nullable=False),
    sa.Column('title', sa.String(length=120), nullable=False),
    sa.Column('description', sa.Text(), nullable=False),
    sa.Column('category', sa.String(length=16), nullable=False),
    sa.Column('venue', sa.String(length=120), nullable=False),
    sa.Column('organizer', sa.String(length=80), nullable=False),
    sa.Column('starts_at', DT(), nullable=False),
    sa.Column('ends_at', DT(), nullable=True),
    sa.Column('capacity', sa.Integer(), nullable=True),
    sa.Column('official', sa.Boolean(), nullable=False),
    sa.Column('status', sa.String(length=12), nullable=False),
    sa.Column('created_by', BIGINT, nullable=True),
    sa.Column('created_at', DT(), nullable=False),
    sa.Column('updated_at', DT(), nullable=False),
    _users_fk('campus_events', 'created_by', 'SET NULL'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_campus_events')),
    )
    op.create_index(op.f('ix_campus_events_starts_at'), 'campus_events', ['starts_at'], unique=False)
    op.create_index(op.f('ix_campus_events_created_by'), 'campus_events', ['created_by'], unique=False)
    op.create_index('ix_campus_events_status_starts', 'campus_events', ['status', 'starts_at'], unique=False)

    op.create_table('event_registrations',
    sa.Column('id', BIGINT, autoincrement=True, nullable=False),
    sa.Column('event_id', BIGINT, nullable=False),
    sa.Column('user_id', BIGINT, nullable=False),
    sa.Column('reminded', sa.Boolean(), nullable=False),
    sa.Column('created_at', DT(), nullable=False),
    sa.ForeignKeyConstraint(['event_id'], ['campus_events.id'], name=op.f('fk_event_registrations_event_id_campus_events'), ondelete='CASCADE'),
    _users_fk('event_registrations', 'user_id', 'CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_event_registrations')),
    sa.UniqueConstraint('event_id', 'user_id', name=op.f('uq_event_registrations_event_id')),
    )
    op.create_index(op.f('ix_event_registrations_event_id'), 'event_registrations', ['event_id'], unique=False)
    op.create_index(op.f('ix_event_registrations_user_id'), 'event_registrations', ['user_id'], unique=False)

    op.create_table('market_listings',
    sa.Column('id', BIGINT, autoincrement=True, nullable=False),
    sa.Column('user_id', BIGINT, nullable=False),
    sa.Column('category', sa.String(length=16), nullable=False),
    sa.Column('title', sa.String(length=100), nullable=False),
    sa.Column('description', sa.Text(), nullable=False),
    sa.Column('price', sa.Integer(), nullable=True),
    sa.Column('status', sa.String(length=8), nullable=False),
    sa.Column('reports', sa.Integer(), nullable=False),
    sa.Column('expires_at', DT(), nullable=False),
    sa.Column('created_at', DT(), nullable=False),
    sa.Column('updated_at', DT(), nullable=False),
    _users_fk('market_listings', 'user_id', 'CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_market_listings')),
    )
    op.create_index(op.f('ix_market_listings_user_id'), 'market_listings', ['user_id'], unique=False)
    op.create_index('ix_market_listings_status_created', 'market_listings', ['status', 'created_at'], unique=False)

    op.create_table('study_groups',
    sa.Column('id', BIGINT, autoincrement=True, nullable=False),
    sa.Column('name', sa.String(length=80), nullable=False),
    sa.Column('subject', sa.String(length=80), nullable=False),
    sa.Column('faculty', sa.String(length=32), nullable=True),
    sa.Column('course', sa.Integer(), nullable=True),
    sa.Column('description', sa.Text(), nullable=False),
    sa.Column('members', sa.Integer(), nullable=False),
    sa.Column('status', sa.String(length=8), nullable=False),
    sa.Column('reports', sa.Integer(), nullable=False),
    sa.Column('created_by', BIGINT, nullable=True),
    sa.Column('created_at', DT(), nullable=False),
    _users_fk('study_groups', 'created_by', 'SET NULL'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_study_groups')),
    )

    op.create_table('study_members',
    sa.Column('id', BIGINT, autoincrement=True, nullable=False),
    sa.Column('group_id', BIGINT, nullable=False),
    sa.Column('user_id', BIGINT, nullable=False),
    sa.Column('created_at', DT(), nullable=False),
    sa.ForeignKeyConstraint(['group_id'], ['study_groups.id'], name=op.f('fk_study_members_group_id_study_groups'), ondelete='CASCADE'),
    _users_fk('study_members', 'user_id', 'CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_study_members')),
    sa.UniqueConstraint('group_id', 'user_id', name=op.f('uq_study_members_group_id')),
    )
    op.create_index(op.f('ix_study_members_group_id'), 'study_members', ['group_id'], unique=False)
    op.create_index(op.f('ix_study_members_user_id'), 'study_members', ['user_id'], unique=False)

    op.create_table('study_resources',
    sa.Column('id', BIGINT, autoincrement=True, nullable=False),
    sa.Column('group_id', BIGINT, nullable=True),
    sa.Column('user_id', BIGINT, nullable=True),
    sa.Column('kind', sa.String(length=8), nullable=False),
    sa.Column('title', sa.String(length=120), nullable=False),
    sa.Column('subject', sa.String(length=80), nullable=False),
    sa.Column('faculty', sa.String(length=32), nullable=True),
    sa.Column('course', sa.Integer(), nullable=True),
    sa.Column('url', sa.String(length=500), nullable=True),
    sa.Column('body', sa.Text(), nullable=False),
    sa.Column('status', sa.String(length=8), nullable=False),
    sa.Column('reports', sa.Integer(), nullable=False),
    sa.Column('created_at', DT(), nullable=False),
    sa.ForeignKeyConstraint(['group_id'], ['study_groups.id'], name=op.f('fk_study_resources_group_id_study_groups'), ondelete='CASCADE'),
    _users_fk('study_resources', 'user_id', 'SET NULL'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_study_resources')),
    )
    op.create_index(op.f('ix_study_resources_group_id'), 'study_resources', ['group_id'], unique=False)
    op.create_index(op.f('ix_study_resources_user_id'), 'study_resources', ['user_id'], unique=False)

    op.create_table('campus_reports',
    sa.Column('id', BIGINT, autoincrement=True, nullable=False),
    sa.Column('target', sa.String(length=12), nullable=False),
    sa.Column('target_id', sa.Integer(), nullable=False),
    sa.Column('user_id', BIGINT, nullable=False),
    sa.Column('reason', sa.String(length=16), nullable=False),
    sa.Column('created_at', DT(), nullable=False),
    _users_fk('campus_reports', 'user_id', 'CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_campus_reports')),
    sa.UniqueConstraint('target', 'target_id', 'user_id', name=op.f('uq_campus_reports_target')),
    )
    op.create_index(op.f('ix_campus_reports_target_id'), 'campus_reports', ['target_id'], unique=False)

    op.create_table('campus_news',
    sa.Column('id', BIGINT, autoincrement=True, nullable=False),
    sa.Column('lang', sa.String(length=4), nullable=False),
    sa.Column('url', sa.String(length=400), nullable=False),
    sa.Column('title', sa.String(length=300), nullable=False),
    sa.Column('excerpt', sa.Text(), nullable=False),
    sa.Column('image', sa.String(length=400), nullable=True),
    sa.Column('published_at', DT(), nullable=True),
    sa.Column('hidden', sa.Boolean(), nullable=False),
    sa.Column('fetched_at', DT(), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_campus_news')),
    sa.UniqueConstraint('url', name=op.f('uq_campus_news_url')),
    )
    op.create_index('ix_campus_news_lang_published', 'campus_news', ['lang', 'published_at'], unique=False)


def downgrade() -> None:
    for table in ('campus_news', 'campus_reports', 'study_resources', 'study_members', 'study_groups', 'market_listings',
                  'event_registrations', 'campus_events', 'voice_updates', 'voice_case_owners', 'voice_cases'):
        op.drop_table(table)
