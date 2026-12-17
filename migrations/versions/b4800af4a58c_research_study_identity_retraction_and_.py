"""Research study identity, retraction and review

Revision ID: b4800af4a58c
Revises: 4373395103ed
Create Date: 2026-12-18

Hand-corrected from autogenerate in the same three ways as the image
migration, because autogenerate reproduces all three every time:

1. ``batch_alter_table`` throughout -- bare ``create_foreign_key`` and
   ``alter_column`` are rejected by SQLite, so the raw output runs on
   PostgreSQL and fails on the test database.
2. ``server_default`` on every NOT NULL addition, or the migration fails on
   any deployment whose ``research_studies`` table already holds rows.
3. Named foreign keys, so the downgrade has something it can actually drop.
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

# Foundry uses dialect-aware custom types (GUID, JSONBType, StringArray);
# autogenerate renders them by their fully qualified name.
import app.database.types

revision = 'b4800af4a58c'
down_revision = '4373395103ed'
branch_labels = None
depends_on = None


VERIFICATION_STATUS = sa.Enum(
    'UNVERIFIED',
    'MACHINE_EXTRACTED',
    'HUMAN_REVIEWED',
    'EXPERT_VERIFIED',
    'DISPUTED',
    name='verificationstatus',
    native_enum=False,
    length=40,
)


def upgrade() -> None:
    with op.batch_alter_table('research_studies') as batch:
        batch.add_column(sa.Column('normalised_doi', sa.String(length=200), nullable=True))
        batch.add_column(sa.Column('title_key', sa.String(length=600), nullable=True))
        batch.add_column(sa.Column('source_url', sa.String(length=2048), nullable=True))
        batch.add_column(sa.Column('reviewed_by_id', app.database.types.GUID(), nullable=True))
        batch.add_column(sa.Column('reviewed_at', sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column('review_notes', sa.Text(), nullable=True))
        batch.add_column(sa.Column('retraction_notes', sa.Text(), nullable=True))
        # Tri-state on purpose: NULL means "not recorded", which is different
        # from "not peer reviewed".
        batch.add_column(sa.Column('peer_reviewed', sa.Boolean(), nullable=True))
        batch.add_column(
            sa.Column('duplicate_of_id', app.database.types.GUID(), nullable=True)
        )

        batch.add_column(
            sa.Column(
                'metadata_source',
                sa.String(length=20),
                nullable=False,
                server_default='manual',
            )
        )
        batch.add_column(
            sa.Column(
                'is_retracted', sa.Boolean(), nullable=False, server_default=sa.false()
            )
        )
        batch.add_column(
            sa.Column(
                'verification_status',
                VERIFICATION_STATUS,
                nullable=False,
                # A study already in the table has not been reviewed.
                server_default='UNVERIFIED',
            )
        )

        batch.create_foreign_key(
            'fk_research_studies_reviewed_by_id_users',
            'users',
            ['reviewed_by_id'],
            ['id'],
            ondelete='SET NULL',
        )
        batch.create_foreign_key(
            'fk_research_studies_duplicate_of_id_research_studies',
            'research_studies',
            ['duplicate_of_id'],
            ['id'],
            ondelete='SET NULL',
        )

    op.create_index(
        op.f('ix_research_studies_normalised_doi'),
        'research_studies',
        ['normalised_doi'],
        unique=False,
    )
    op.create_index(
        op.f('ix_research_studies_title_key'), 'research_studies', ['title_key'], unique=False
    )
    op.create_index(
        op.f('ix_research_studies_verification_status'),
        'research_studies',
        ['verification_status'],
        unique=False,
    )
    op.create_index(
        op.f('ix_research_studies_duplicate_of_id'),
        'research_studies',
        ['duplicate_of_id'],
        unique=False,
    )

    # Backfill done; the application supplies all three on every insert.
    with op.batch_alter_table('research_studies') as batch:
        batch.alter_column('metadata_source', server_default=None)
        batch.alter_column('is_retracted', server_default=None)
        batch.alter_column('verification_status', server_default=None)


def downgrade() -> None:
    op.drop_index(op.f('ix_research_studies_duplicate_of_id'), table_name='research_studies')
    op.drop_index(
        op.f('ix_research_studies_verification_status'), table_name='research_studies'
    )
    op.drop_index(op.f('ix_research_studies_title_key'), table_name='research_studies')
    op.drop_index(op.f('ix_research_studies_normalised_doi'), table_name='research_studies')

    with op.batch_alter_table('research_studies') as batch:
        batch.drop_constraint(
            'fk_research_studies_duplicate_of_id_research_studies', type_='foreignkey'
        )
        batch.drop_constraint(
            'fk_research_studies_reviewed_by_id_users', type_='foreignkey'
        )
        for column in (
            'duplicate_of_id',
            'peer_reviewed',
            'retraction_notes',
            'is_retracted',
            'review_notes',
            'reviewed_at',
            'reviewed_by_id',
            'verification_status',
            'metadata_source',
            'source_url',
            'title_key',
            'normalised_doi',
        ):
            batch.drop_column(column)
