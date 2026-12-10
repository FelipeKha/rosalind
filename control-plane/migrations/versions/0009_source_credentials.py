"""Add per-source-account JMAP credential records.

Revision ID: 0009_source_credentials
Revises: 0008_service_credentials
Create Date: 2026-12-10

The plaintext app password lives in the secret store; this table records the
mailbox, the Stalwart app-password id, and the secret reference so the control
plane can rotate/revoke it and source workers can resolve it by reference.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009_source_credentials"
down_revision: str | None = "0008_service_credentials"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "control"
_STATUSES = ("active", "rotating", "revoked")


def upgrade() -> None:
    statuses = ", ".join(f"'{value}'" for value in _STATUSES)
    op.create_table(
        "source_credentials",
        sa.Column("environment_id", sa.Uuid(), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("mailbox_address", sa.Text(), nullable=False),
        sa.Column("stalwart_app_password_id", sa.Text(), nullable=True),
        sa.Column("secret_ref", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default="active"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("rotated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            f"status IN ({statuses})",
            name="ck_source_credentials_status",
        ),
        sa.ForeignKeyConstraint(
            ["environment_id"],
            [f"{SCHEMA}.environments.environment_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("environment_id", "account_id"),
        schema=SCHEMA,
    )


def downgrade() -> None:
    op.drop_table("source_credentials", schema=SCHEMA)
