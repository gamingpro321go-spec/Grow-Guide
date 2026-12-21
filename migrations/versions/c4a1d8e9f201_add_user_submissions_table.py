"""Add user_submissions table for mobile app reports and feedback

Revision ID: c4a1d8e9f201
Revises: 79537c259bfa
Create Date: 2026-12-21
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from app.database.types import GUID, JSONBType

revision = "c4a1d8e9f201"
down_revision = "79537c259bfa"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "user_submissions",
        sa.Column("id", GUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("submission_type", sa.String(length=40), nullable=False),
        sa.Column("crop_or_subject", sa.String(length=160), nullable=True),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("details", sa.Text(), nullable=False),
        sa.Column("region", sa.String(length=160), nullable=True),
        sa.Column("language_code", sa.String(length=16), nullable=False, server_default="en"),
        sa.Column("reporter_name", sa.String(length=120), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="pending"),
        sa.Column("reviewer_notes", sa.Text(), nullable=True),
        sa.Column("reviewed_by_id", GUID(), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("client_app_version", sa.String(length=32), nullable=True),
        sa.Column("metadata_json", JSONBType(), nullable=False),
        sa.ForeignKeyConstraint(["reviewed_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_user_submissions_status", "user_submissions", ["status"])
    op.create_index(
        "ix_user_submissions_submission_type", "user_submissions", ["submission_type"]
    )

    connection = op.get_bind()
    if connection.dialect.name == "postgresql":
        connection.execute(
            sa.text("ALTER TABLE public.user_submissions ENABLE ROW LEVEL SECURITY")
        )


def downgrade() -> None:
    op.drop_index("ix_user_submissions_submission_type", table_name="user_submissions")
    op.drop_index("ix_user_submissions_status", table_name="user_submissions")
    op.drop_table("user_submissions")
