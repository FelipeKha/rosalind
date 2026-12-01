"""Create the per-user content schema.

Revision ID: 0001_content_schema
Revises:
Create Date: 2026-12-01

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001_content_schema"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "content"
JSONB = postgresql.JSONB(astext_type=sa.Text())


def upgrade() -> None:
    op.execute(f'CREATE SCHEMA IF NOT EXISTS "{SCHEMA}"')

    op.create_table(
        "processing_profiles",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("fingerprint", sa.Text(), nullable=False),
        sa.Column("parser_name", sa.Text(), nullable=False),
        sa.Column("parser_version", sa.Text(), nullable=False),
        sa.Column("html_normaliser_version", sa.Text(), nullable=False),
        sa.Column("body_selection_version", sa.Text(), nullable=False),
        sa.Column("attachment_extractor_versions", JSONB, nullable=False),
        sa.Column("limits", JSONB, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("fingerprint"),
        schema=SCHEMA,
    )

    op.create_table(
        "extraction_runs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("resource_id", sa.Uuid(), nullable=False),
        sa.Column("source_account_id", sa.Uuid(), nullable=False),
        sa.Column("source_generation", sa.BigInteger(), nullable=False),
        sa.Column("processing_profile_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.Column("last_error_category", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('pending', 'processing', 'completed', 'partial', "
            "'retryable_failure', 'failed', 'cancelled', 'stale', 'deleted')",
            name="ck_extraction_runs_status",
        ),
        sa.ForeignKeyConstraint(
            ["processing_profile_id"], [f"{SCHEMA}.processing_profiles.id"]
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "resource_id",
            "source_generation",
            "processing_profile_id",
            name="uq_extraction_run_resource_generation_profile",
        ),
        schema=SCHEMA,
    )

    op.create_table(
        "attachments",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("resource_id", sa.Uuid(), nullable=False),
        sa.Column("source_generation", sa.BigInteger(), nullable=False),
        sa.Column("part_id", sa.Text(), nullable=False),
        sa.Column("part_index", sa.Integer(), nullable=False),
        sa.Column("filename", sa.Text(), nullable=True),
        sa.Column("declared_mime", sa.Text(), nullable=True),
        sa.Column("detected_mime", sa.Text(), nullable=True),
        sa.Column("disposition", sa.Text(), nullable=True),
        sa.Column("content_id", sa.Text(), nullable=True),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("sha256", sa.Text(), nullable=False),
        sa.Column("extraction_status", sa.Text(), nullable=False),
        sa.Column("extractor_name", sa.Text(), nullable=True),
        sa.Column("extractor_version", sa.Text(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("truncated", sa.Boolean(), nullable=False),
        sa.Column("page_count", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "extraction_status IN ('pending', 'done', 'empty', 'needs_ocr', "
            "'unsupported', 'too_large', 'encrypted', 'failed', 'rejected_limit')",
            name="ck_attachments_extraction_status",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "resource_id",
            "source_generation",
            "part_id",
            name="uq_attachments_resource_generation_part",
        ),
        schema=SCHEMA,
    )

    op.create_table(
        "extracted_contents",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("extraction_run_id", sa.Uuid(), nullable=False),
        sa.Column("resource_id", sa.Uuid(), nullable=False),
        sa.Column("source_generation", sa.BigInteger(), nullable=False),
        sa.Column("processing_profile_id", sa.Uuid(), nullable=False),
        sa.Column("content_kind", sa.Text(), nullable=False),
        sa.Column("attachment_id", sa.Uuid(), nullable=True),
        sa.Column("original_content_hash", sa.Text(), nullable=False),
        sa.Column("extracted_content_hash", sa.Text(), nullable=False),
        sa.Column("raw_text", sa.Text(), nullable=True),
        sa.Column("normalised_text", sa.Text(), nullable=True),
        sa.Column("original_html", sa.Text(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "content_kind IN ('email_body', 'attachment_text', "
            "'inline_resource_metadata', 'nested_email')",
            name="ck_extracted_contents_kind",
        ),
        sa.ForeignKeyConstraint(
            ["extraction_run_id"],
            [f"{SCHEMA}.extraction_runs.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["attachment_id"], [f"{SCHEMA}.attachments.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["processing_profile_id"], [f"{SCHEMA}.processing_profiles.id"]
        ),
        sa.PrimaryKeyConstraint("id"),
        schema=SCHEMA,
    )
    op.create_index(
        "uq_extracted_body",
        "extracted_contents",
        [
            "resource_id",
            "source_generation",
            "content_kind",
            "processing_profile_id",
        ],
        unique=True,
        schema=SCHEMA,
        postgresql_where=sa.text("attachment_id IS NULL"),
    )
    op.create_index(
        "uq_extracted_attachment",
        "extracted_contents",
        [
            "resource_id",
            "source_generation",
            "content_kind",
            "processing_profile_id",
            "attachment_id",
        ],
        unique=True,
        schema=SCHEMA,
        postgresql_where=sa.text("attachment_id IS NOT NULL"),
    )

    op.create_table(
        "extraction_errors",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("extraction_run_id", sa.Uuid(), nullable=False),
        sa.Column("attachment_id", sa.Uuid(), nullable=True),
        sa.Column("category", sa.Text(), nullable=False),
        sa.Column("detail", sa.Text(), nullable=True),
        sa.Column("terminal", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["extraction_run_id"],
            [f"{SCHEMA}.extraction_runs.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["attachment_id"], [f"{SCHEMA}.attachments.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        schema=SCHEMA,
    )

    op.create_table(
        "outbox_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("event_type", sa.Text(), nullable=False),
        sa.Column("aggregate_type", sa.Text(), nullable=False),
        sa.Column("aggregate_id", sa.Uuid(), nullable=False),
        sa.Column("aggregate_generation", sa.BigInteger(), nullable=True),
        sa.Column("payload", JSONB, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_content_outbox_pending",
        "outbox_events",
        ["created_at"],
        schema=SCHEMA,
        postgresql_where=sa.text("published_at IS NULL"),
    )

    op.create_table(
        "purge_state",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("resource_id", sa.Uuid(), nullable=False),
        sa.Column("source_generation", sa.BigInteger(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('pending', 'completed', 'failed')",
            name="ck_purge_state_status",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "resource_id", "source_generation", name="uq_purge_resource_generation"
        ),
        schema=SCHEMA,
    )


def downgrade() -> None:
    op.drop_table("purge_state", schema=SCHEMA)
    op.drop_index(
        "ix_content_outbox_pending",
        table_name="outbox_events",
        schema=SCHEMA,
        postgresql_where=sa.text("published_at IS NULL"),
    )
    op.drop_table("outbox_events", schema=SCHEMA)
    op.drop_table("extraction_errors", schema=SCHEMA)
    op.drop_index(
        "uq_extracted_attachment",
        table_name="extracted_contents",
        schema=SCHEMA,
        postgresql_where=sa.text("attachment_id IS NOT NULL"),
    )
    op.drop_index(
        "uq_extracted_body",
        table_name="extracted_contents",
        schema=SCHEMA,
        postgresql_where=sa.text("attachment_id IS NULL"),
    )
    op.drop_table("extracted_contents", schema=SCHEMA)
    op.drop_table("attachments", schema=SCHEMA)
    op.drop_table("extraction_runs", schema=SCHEMA)
    op.drop_table("processing_profiles", schema=SCHEMA)
    op.execute(f'DROP SCHEMA IF EXISTS "{SCHEMA}" CASCADE')
