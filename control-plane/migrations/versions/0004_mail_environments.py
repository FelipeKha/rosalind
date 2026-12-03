"""Add per-user mail environments to the control plane.

Revision ID: 0004_mail_environments
Revises: 0003_account_status
Create Date: 2026-12-03

A mail environment is one isolated Stalwart pod backed by a dedicated
PostgreSQL database and S3 bucket. This table stores lifecycle and routing
metadata only; it never stores credentials or message content.

``control.environments`` remains the registry for per-user data-warehouse
databases, so the existing cross-service column contract is unchanged.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004_mail_environments"
down_revision: str | None = "0003_account_status"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "control"

_STATUSES = (
    "requested",
    "provisioning",
    "ready",
    "suspended",
    "deleting",
    "deleted",
    "failed",
)


def upgrade() -> None:
    statuses = ", ".join(f"'{value}'" for value in _STATUSES)
    op.create_table(
        "mail_environments",
        sa.Column("environment_id", sa.Uuid(), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default="requested"),
        sa.Column("runtime_type", sa.Text(), nullable=False, server_default="docker"),
        sa.Column("runtime_ref", sa.Text(), nullable=True),
        sa.Column("private_endpoint", sa.Text(), nullable=True),
        sa.Column("volume_ref", sa.Text(), nullable=True),
        sa.Column("postgres_cluster_id", sa.Text(), nullable=True),
        sa.Column("database_name", sa.Text(), nullable=True),
        sa.Column("database_secret_ref", sa.Text(), nullable=True),
        sa.Column("s3_bucket", sa.Text(), nullable=True),
        sa.Column("s3_secret_ref", sa.Text(), nullable=True),
        sa.Column("object_prefix", sa.Text(), nullable=True),
        sa.Column("config_ref", sa.Text(), nullable=True),
        sa.Column("provisioning_operation_id", sa.Text(), nullable=True),
        sa.Column("last_readiness_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_readiness_ok", sa.Boolean(), nullable=True),
        sa.Column("failure_code", sa.Text(), nullable=True),
        sa.Column("failure_message", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            f"status IN ({statuses})", name="ck_mail_environments_status"
        ),
        sa.CheckConstraint(
            "runtime_type IN ('docker')",
            name="ck_mail_environments_runtime_type",
        ),
        sa.ForeignKeyConstraint(
            ["account_id"],
            [f"{SCHEMA}.accounts.account_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("environment_id"),
        sa.UniqueConstraint(
            "provisioning_operation_id",
            name="uq_mail_environments_operation_id",
        ),
        schema=SCHEMA,
    )

    op.create_index(
        "ix_mail_environments_account",
        "mail_environments",
        ["account_id"],
        schema=SCHEMA,
    )
    op.create_index(
        "uq_mail_environments_account_live",
        "mail_environments",
        ["account_id"],
        unique=True,
        schema=SCHEMA,
        postgresql_where=sa.text("status <> 'deleted'"),
    )


def downgrade() -> None:
    op.drop_index(
        "uq_mail_environments_account_live",
        table_name="mail_environments",
        schema=SCHEMA,
    )
    op.drop_index(
        "ix_mail_environments_account",
        table_name="mail_environments",
        schema=SCHEMA,
    )
    op.drop_table("mail_environments", schema=SCHEMA)
