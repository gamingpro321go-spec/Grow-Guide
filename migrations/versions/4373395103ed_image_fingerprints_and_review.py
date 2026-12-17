"""Image fingerprints and review

Revision ID: 4373395103ed
Revises: d613dfcfb09a
Create Date: 2026-12-17

Written with ``batch_alter_table`` throughout. Autogenerate emitted bare
``op.create_foreign_key`` and ``op.alter_column`` calls, which SQLite refuses
outright ("No support for ALTER of constraints"), so the migration ran on
PostgreSQL and failed on the test database. Batch mode performs a plain ALTER
on PostgreSQL and a copy-and-move on SQLite, so one migration serves both --
which is the whole point of the dialect-aware column types this schema uses.
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

# Foundry uses dialect-aware custom types (GUID, JSONBType, StringArray);
# autogenerate renders them by their fully qualified name.
import app.database.types

revision = '4373395103ed'
down_revision = 'd613dfcfb09a'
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
    with op.batch_alter_table('image_assets') as batch:
        # --- fingerprint, all nullable --------------------------------------
        # NULL is how "not analysed" is distinguished from "analysed and found
        # to be 0x0", so none of these get a default.
        batch.add_column(sa.Column('content_sha256', sa.String(length=64), nullable=True))
        batch.add_column(sa.Column('difference_hash', sa.String(length=32), nullable=True))
        batch.add_column(sa.Column('average_hash', sa.String(length=32), nullable=True))
        batch.add_column(sa.Column('width', sa.Integer(), nullable=True))
        batch.add_column(sa.Column('height', sa.Integer(), nullable=True))
        batch.add_column(sa.Column('image_format', sa.String(length=20), nullable=True))
        batch.add_column(sa.Column('colour_mode', sa.String(length=20), nullable=True))
        batch.add_column(sa.Column('size_bytes', sa.Integer(), nullable=True))
        batch.add_column(sa.Column('analysed_at', sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column('analysis_error', sa.Text(), nullable=True))

        # --- NOT NULL additions need a server_default -----------------------
        # Without one, this migration fails on any deployment whose
        # image_assets table already holds rows.
        batch.add_column(
            sa.Column(
                'has_exif', sa.Boolean(), nullable=False, server_default=sa.false()
            )
        )
        batch.add_column(
            sa.Column(
                'is_featureless', sa.Boolean(), nullable=False, server_default=sa.false()
            )
        )
        batch.add_column(
            sa.Column(
                'verification_status',
                VERIFICATION_STATUS,
                nullable=False,
                # Any pre-existing image is unverified by definition: no one
                # has reviewed it.
                server_default='UNVERIFIED',
            )
        )

        # --- review ---------------------------------------------------------
        batch.add_column(
            sa.Column('reviewed_by_id', app.database.types.GUID(), nullable=True)
        )
        batch.add_column(sa.Column('reviewed_at', sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column('review_notes', sa.Text(), nullable=True))
        batch.add_column(sa.Column('subject_label', sa.String(length=300), nullable=True))
        batch.add_column(
            sa.Column('duplicate_of_id', app.database.types.GUID(), nullable=True)
        )

        # Named explicitly: autogenerate emits None, which PostgreSQL accepts on
        # creation but leaves the downgrade with nothing to drop.
        batch.create_foreign_key(
            'fk_image_assets_reviewed_by_id_users',
            'users',
            ['reviewed_by_id'],
            ['id'],
            ondelete='SET NULL',
        )
        batch.create_foreign_key(
            'fk_image_assets_duplicate_of_id_image_assets',
            'image_assets',
            ['duplicate_of_id'],
            ['id'],
            ondelete='SET NULL',
        )

    op.create_index(
        op.f('ix_image_assets_content_sha256'), 'image_assets', ['content_sha256'], unique=False
    )
    op.create_index(
        op.f('ix_image_assets_difference_hash'), 'image_assets', ['difference_hash'], unique=False
    )
    op.create_index(
        op.f('ix_image_assets_average_hash'), 'image_assets', ['average_hash'], unique=False
    )
    op.create_index(
        op.f('ix_image_assets_duplicate_of_id'), 'image_assets', ['duplicate_of_id'], unique=False
    )
    op.create_index(
        op.f('ix_image_assets_subject_label'), 'image_assets', ['subject_label'], unique=False
    )
    op.create_index(
        op.f('ix_image_assets_verification_status'),
        'image_assets',
        ['verification_status'],
        unique=False,
    )

    # The application sets all three on every insert, so the server defaults
    # have done their backfill job and are removed.
    with op.batch_alter_table('image_assets') as batch:
        batch.alter_column('has_exif', server_default=None)
        batch.alter_column('is_featureless', server_default=None)
        batch.alter_column('verification_status', server_default=None)


def downgrade() -> None:
    op.drop_index(op.f('ix_image_assets_verification_status'), table_name='image_assets')
    op.drop_index(op.f('ix_image_assets_subject_label'), table_name='image_assets')
    op.drop_index(op.f('ix_image_assets_duplicate_of_id'), table_name='image_assets')
    op.drop_index(op.f('ix_image_assets_average_hash'), table_name='image_assets')
    op.drop_index(op.f('ix_image_assets_difference_hash'), table_name='image_assets')
    op.drop_index(op.f('ix_image_assets_content_sha256'), table_name='image_assets')

    with op.batch_alter_table('image_assets') as batch:
        batch.drop_constraint(
            'fk_image_assets_duplicate_of_id_image_assets', type_='foreignkey'
        )
        batch.drop_constraint('fk_image_assets_reviewed_by_id_users', type_='foreignkey')
        for column in (
            'duplicate_of_id',
            'subject_label',
            'review_notes',
            'reviewed_at',
            'reviewed_by_id',
            'verification_status',
            'is_featureless',
            'has_exif',
            'analysis_error',
            'analysed_at',
            'size_bytes',
            'colour_mode',
            'image_format',
            'height',
            'width',
            'average_hash',
            'difference_hash',
            'content_sha256',
        ):
            batch.drop_column(column)
