"""Add connector grants for user-authorized AI client connections.

Revision ID: 0011_connector_grants
Revises: 0010_retrieval_service_role
Create Date: 2026-12-11

A connector grant records one user-authorized connection between an external AI
client and Rosalind. It stores identity/routing metadata and consented scopes
only: never tokens, secrets or personal content.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0011_connector_grants"
down_revision: str | None = "0010_retrieval_service_role"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "control"

_STATUSES = ("pending", "active", "revoked", "expired")


def upgrade() -> None:
    statuses = ", ".join(f"'{value}'" for value in _STATUSES)
    op.create_table(
        "connector_grants",
        sa.Column("connection_id", sa.Uuid(), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("keycloak_subject", sa.Text(), nullable=False),
        sa.Column("oauth_client_id", sa.Text(), nullable=False),
        sa.Column("client_display_name", sa.Text(), nullable=True),
        sa.Column("granted_scopes", JSONB(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default="active"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revocation_reason", sa.Text(), nullable=True),
        sa.CheckConstraint(
            f"status IN ({statuses})", name="ck_connector_grants_status"
        ),
        sa.ForeignKeyConstraint(
            ["account_id"],
            [f"{SCHEMA}.accounts.account_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("connection_id"),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_connector_grants_account",
        "connector_grants",
        ["account_id"],
        schema=SCHEMA,
    )
    op.create_index(
        "ix_connector_grants_account_status",
        "connector_grants",
        ["account_id", "status"],
        schema=SCHEMA,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_connector_grants_account_status",
        table_name="connector_grants",
        schema=SCHEMA,
    )
    op.drop_index(
        "ix_connector_grants_account",
        table_name="connector_grants",
        schema=SCHEMA,
    )
    op.drop_table("connector_grants", schema=SCHEMA)
