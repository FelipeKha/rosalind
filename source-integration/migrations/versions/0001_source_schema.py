"""Create the per-user source schema.

Revision ID: 0001_source_schema
Revises:
Create Date: 2026-12-01

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001_source_schema"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "source"
JSONB = postgresql.JSONB(astext_type=sa.Text())


def upgrade() -> None:
    op.execute(f'CREATE SCHEMA IF NOT EXISTS "{SCHEMA}"')

    op.create_table(
        "source_accounts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("environment_id", sa.Uuid(), nullable=False),
        sa.Column("source_type", sa.Text(), nullable=False),
        sa.Column("account_name", sa.Text(), nullable=False),
        sa.Column("endpoint_reference", sa.Text(), nullable=False),
        sa.Column("credential_secret_ref", sa.Text(), nullable=False),
        sa.Column("provider_account_id", sa.Text(), nullable=True),
        sa.Column("connection_status", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "connection_status IN ('active', 'paused', 'error', 'disconnected')",
            name="ck_source_accounts_status",
        ),
        sa.UniqueConstraint(
            "environment_id",
            "source_type",
            "provider_account_id",
            name="uq_source_accounts_provider",
        ),
        sa.PrimaryKeyConstraint("id"),
        schema=SCHEMA,
    )

    op.create_table(
        "source_sync_states",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("source_account_id", sa.Uuid(), nullable=False),
        sa.Column("object_type", sa.Text(), nullable=False),
        sa.Column("state_token", sa.Text(), nullable=True),
        sa.Column("initial_sync_status", sa.Text(), nullable=False),
        sa.Column("initial_sync_cursor", JSONB, nullable=True),
        sa.Column("last_successful_sync_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error_code", sa.Text(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["source_account_id"],
            [f"{SCHEMA}.source_accounts.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "source_account_id", "object_type", name="uq_sync_state_account_type"
        ),
        schema=SCHEMA,
    )

    op.create_table(
        "mailboxes",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("source_account_id", sa.Uuid(), nullable=False),
        sa.Column("source_mailbox_id", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("parent_source_id", sa.Text(), nullable=True),
        sa.Column("role", sa.Text(), nullable=True),
        sa.Column("attributes", JSONB, nullable=False),
        sa.Column("source_status", sa.Text(), nullable=False),
        sa.Column("source_updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["source_account_id"],
            [f"{SCHEMA}.source_accounts.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "source_account_id",
            "source_mailbox_id",
            name="uq_mailboxes_account_source",
        ),
        schema=SCHEMA,
    )

    op.create_table(
        "emails",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("source_account_id", sa.Uuid(), nullable=False),
        sa.Column("source_email_id", sa.Text(), nullable=False),
        sa.Column("source_thread_id", sa.Text(), nullable=True),
        sa.Column("source_blob_id", sa.Text(), nullable=True),
        sa.Column("rfc_message_id", sa.Text(), nullable=True),
        sa.Column("source_fingerprint", sa.Text(), nullable=True),
        sa.Column("source_status", sa.Text(), nullable=False),
        sa.Column("source_generation", sa.BigInteger(), nullable=False),
        sa.Column("subject", sa.Text(), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("size_bytes", sa.BigInteger(), nullable=True),
        sa.Column("has_attachment", sa.Boolean(), nullable=False),
        sa.Column("keywords", JSONB, nullable=False),
        sa.Column("participants", JSONB, nullable=False),
        sa.Column("source_metadata", JSONB, nullable=False),
        sa.Column("raw_object_key", sa.Text(), nullable=True),
        sa.Column("raw_sha256", sa.Text(), nullable=True),
        sa.Column("raw_capture_status", sa.Text(), nullable=False),
        sa.Column("source_created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("source_updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "source_status IN ('active', 'trashed', 'deleted', 'source_unavailable')",
            name="ck_emails_source_status",
        ),
        sa.CheckConstraint(
            "raw_capture_status IN ('not_required', 'pending', 'captured', 'failed')",
            name="ck_emails_capture_status",
        ),
        sa.ForeignKeyConstraint(
            ["source_account_id"],
            [f"{SCHEMA}.source_accounts.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "source_account_id", "source_email_id", name="uq_emails_account_source"
        ),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_emails_account_status",
        "emails",
        ["source_account_id", "source_status"],
        schema=SCHEMA,
    )
    op.create_index(
        "ix_emails_capture_status",
        "emails",
        ["raw_capture_status"],
        schema=SCHEMA,
    )

    op.create_table(
        "email_mailboxes",
        sa.Column("email_id", sa.Uuid(), nullable=False),
        sa.Column("mailbox_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["email_id"], [f"{SCHEMA}.emails.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["mailbox_id"], [f"{SCHEMA}.mailboxes.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("email_id", "mailbox_id"),
        schema=SCHEMA,
    )

    op.create_table(
        "deletion_tombstones",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("source_account_id", sa.Uuid(), nullable=False),
        sa.Column("resource_id", sa.Uuid(), nullable=False),
        sa.Column("source_object_id", sa.Text(), nullable=False),
        sa.Column("resource_generation", sa.BigInteger(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("source_state_token", sa.Text(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("purge_status", sa.Text(), nullable=False),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "purge_status IN ('pending', 'completed', 'failed')",
            name="ck_tombstones_purge_status",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "resource_id",
            "resource_generation",
            name="uq_tombstones_resource_gen",
        ),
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
        "ix_outbox_pending",
        "outbox_events",
        ["created_at"],
        schema=SCHEMA,
        postgresql_where=sa.text("published_at IS NULL"),
    )


def downgrade() -> None:
    op.drop_index(
        "ix_outbox_pending",
        table_name="outbox_events",
        schema=SCHEMA,
        postgresql_where=sa.text("published_at IS NULL"),
    )
    op.drop_table("outbox_events", schema=SCHEMA)
    op.drop_table("deletion_tombstones", schema=SCHEMA)
    op.drop_table("email_mailboxes", schema=SCHEMA)
    op.drop_index("ix_emails_capture_status", table_name="emails", schema=SCHEMA)
    op.drop_index("ix_emails_account_status", table_name="emails", schema=SCHEMA)
    op.drop_table("emails", schema=SCHEMA)
    op.drop_table("mailboxes", schema=SCHEMA)
    op.drop_table("source_sync_states", schema=SCHEMA)
    op.drop_table("source_accounts", schema=SCHEMA)
    op.execute(f'DROP SCHEMA IF EXISTS "{SCHEMA}" CASCADE')
