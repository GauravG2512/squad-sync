"""Add teams, chat, friendships, news, reports and users.is_admin

Revision ID: 0003_add_social_tables
Revises: 0002_add_game_accounts_and_stats
Create Date: 2026-12-26 13:18:27.656169

Every step is skipped if it already exists, because the app used to create these tables at startup.

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = '0003_add_social_tables'
down_revision: Union[str, None] = '0002_add_game_accounts_and_stats'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


NEW_COLUMNS = [
    ("users", sa.Column("is_admin", sa.Boolean(), server_default=sa.false(), nullable=False)),
    ("gamer_dna", sa.Column("confidence", sa.Integer(), server_default="50", nullable=False)),
    ("gamer_profiles", sa.Column("display_name", sa.String(length=100), nullable=True)),
    ("gamer_profiles", sa.Column("preferred_games", sa.JSON(), server_default="[]", nullable=False)),
    ("gamer_profiles", sa.Column("preferred_roles", sa.JSON(), server_default="[]", nullable=False)),
    ("gamer_profiles", sa.Column("availability", sa.String(length=255), nullable=True)),
    ("gamer_profiles", sa.Column("avatar", sa.String(length=512), nullable=True)),
]

NEW_INDEXES = [
    ("ix_gamer_dna_role_confidence", "gamer_dna", ["primary_role", "confidence"]),
    ("ix_gamer_profiles_region_created", "gamer_profiles", ["region", "created_at"]),
    ("ix_survey_answers_category", "survey_answers", ["category"]),
    ("ix_survey_answers_category_score", "survey_answers", ["category", "score"]),
]


def upgrade() -> None:
    op.create_table('news_articles',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('title', sa.String(length=255), nullable=False),
        sa.Column('summary', sa.Text(), nullable=False),
        sa.Column('content', sa.Text(), nullable=True),
        sa.Column('source_url', sa.String(length=512), nullable=True),
        sa.Column('image_url', sa.String(length=512), nullable=True),
        sa.Column('game', sa.String(length=50), nullable=False),
        sa.Column('category', sa.String(length=50), nullable=False),
        sa.Column('published_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_news_articles')),
        if_not_exists=True,
    )
    op.create_index(op.f('ix_news_articles_category'), 'news_articles', ['category'], unique=False, if_not_exists=True)
    op.create_index(op.f('ix_news_articles_game'), 'news_articles', ['game'], unique=False, if_not_exists=True)
    op.create_index(op.f('ix_news_articles_id'), 'news_articles', ['id'], unique=False, if_not_exists=True)
    op.create_table('friendships',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('requester_id', sa.Uuid(), nullable=False),
        sa.Column('addressee_id', sa.Uuid(), nullable=False),
        sa.Column('status', sa.String(length=20), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['addressee_id'], ['users.id'], name=op.f('fk_friendships_addressee_id_users'), ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['requester_id'], ['users.id'], name=op.f('fk_friendships_requester_id_users'), ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_friendships')),
        sa.UniqueConstraint('requester_id', 'addressee_id', name='uq_friendships_requester_addressee'),
        if_not_exists=True,
    )
    op.create_index(op.f('ix_friendships_addressee_id'), 'friendships', ['addressee_id'], unique=False, if_not_exists=True)
    op.create_index(op.f('ix_friendships_id'), 'friendships', ['id'], unique=False, if_not_exists=True)
    op.create_index(op.f('ix_friendships_requester_id'), 'friendships', ['requester_id'], unique=False, if_not_exists=True)
    op.create_index(op.f('ix_friendships_status'), 'friendships', ['status'], unique=False, if_not_exists=True)
    op.create_table('teams',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('name', sa.String(length=100), nullable=False),
        sa.Column('game', sa.String(length=50), nullable=False),
        sa.Column('owner_id', sa.Uuid(), nullable=False),
        sa.Column('description', sa.String(length=500), nullable=True),
        sa.Column('synergy_score', sa.Float(), nullable=False),
        sa.Column('max_members', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['owner_id'], ['users.id'], name=op.f('fk_teams_owner_id_users'), ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_teams')),
        if_not_exists=True,
    )
    op.create_index(op.f('ix_teams_game'), 'teams', ['game'], unique=False, if_not_exists=True)
    op.create_index(op.f('ix_teams_id'), 'teams', ['id'], unique=False, if_not_exists=True)
    op.create_index(op.f('ix_teams_name'), 'teams', ['name'], unique=False, if_not_exists=True)
    op.create_index(op.f('ix_teams_owner_id'), 'teams', ['owner_id'], unique=False, if_not_exists=True)
    op.create_table('user_reports',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('reporter_id', sa.Uuid(), nullable=False),
        sa.Column('reported_user_id', sa.Uuid(), nullable=False),
        sa.Column('reason', sa.String(length=100), nullable=False),
        sa.Column('details', sa.Text(), nullable=True),
        sa.Column('status', sa.String(length=20), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['reported_user_id'], ['users.id'], name=op.f('fk_user_reports_reported_user_id_users'), ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['reporter_id'], ['users.id'], name=op.f('fk_user_reports_reporter_id_users'), ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_user_reports')),
        if_not_exists=True,
    )
    op.create_index(op.f('ix_user_reports_id'), 'user_reports', ['id'], unique=False, if_not_exists=True)
    op.create_index(op.f('ix_user_reports_reported_user_id'), 'user_reports', ['reported_user_id'], unique=False, if_not_exists=True)
    op.create_index(op.f('ix_user_reports_reporter_id'), 'user_reports', ['reporter_id'], unique=False, if_not_exists=True)
    op.create_index(op.f('ix_user_reports_status'), 'user_reports', ['status'], unique=False, if_not_exists=True)
    op.create_table('chat_messages',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('sender_id', sa.Uuid(), nullable=False),
        sa.Column('recipient_id', sa.Uuid(), nullable=True),
        sa.Column('team_id', sa.Uuid(), nullable=True),
        sa.Column('content', sa.Text(), nullable=False),
        sa.Column('is_read', sa.Boolean(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['recipient_id'], ['users.id'], name=op.f('fk_chat_messages_recipient_id_users'), ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['sender_id'], ['users.id'], name=op.f('fk_chat_messages_sender_id_users'), ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['team_id'], ['teams.id'], name=op.f('fk_chat_messages_team_id_teams'), ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_chat_messages')),
        if_not_exists=True,
    )
    op.create_index(op.f('ix_chat_messages_id'), 'chat_messages', ['id'], unique=False, if_not_exists=True)
    op.create_index(op.f('ix_chat_messages_recipient_id'), 'chat_messages', ['recipient_id'], unique=False, if_not_exists=True)
    op.create_index(op.f('ix_chat_messages_sender_id'), 'chat_messages', ['sender_id'], unique=False, if_not_exists=True)
    op.create_index(op.f('ix_chat_messages_team_id'), 'chat_messages', ['team_id'], unique=False, if_not_exists=True)
    op.create_table('team_members',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('team_id', sa.Uuid(), nullable=False),
        sa.Column('user_id', sa.Uuid(), nullable=False),
        sa.Column('role', sa.String(length=50), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['team_id'], ['teams.id'], name=op.f('fk_team_members_team_id_teams'), ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_team_members_user_id_users'), ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_team_members')),
        sa.UniqueConstraint('team_id', 'user_id', name='uq_team_members_team_user'),
        if_not_exists=True,
    )
    op.create_index(op.f('ix_team_members_id'), 'team_members', ['id'], unique=False, if_not_exists=True)
    op.create_index(op.f('ix_team_members_team_id'), 'team_members', ['team_id'], unique=False, if_not_exists=True)
    op.create_index(op.f('ix_team_members_user_id'), 'team_members', ['user_id'], unique=False, if_not_exists=True)

    for table, column in NEW_COLUMNS:
        op.add_column(table, column, if_not_exists=True)

    for name, table, columns in NEW_INDEXES:
        op.create_index(name, table, columns, unique=False, if_not_exists=True)


def downgrade() -> None:
    for name, table, _ in NEW_INDEXES:
        op.drop_index(name, table_name=table, if_exists=True)
    for table, column in NEW_COLUMNS:
        op.drop_column(table, column.name, if_exists=True)
    for table in ("team_members", "chat_messages", "user_reports", "teams", "friendships", "news_articles"):
        op.drop_table(table, if_exists=True)
