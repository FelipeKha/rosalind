"""Add control-plane accounts and Keycloak principal bindings.

Revision ID: 0002_control_principals
Revises: 0001_control_schema
Create Date: 2026-12-02

Keycloak is the sole authentication authority. These tables only map a
validated ``(issuer, subject)`` to a Rosalind account so the compute plane can
resolve the correct per-user environment. No credentials are stored.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002_control_principals"
down_revision: str | None = "0001_control_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "control"


def upgrade() -> None:
    op.create_table(
        "accounts",
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("account_id"),
        schema=SCHEMA,
    )

    op.create_table(
        "principals",
        sa.Column("issuer", sa.Text(), nullable=False),
        sa.Column("subject", sa.Text(), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["account_id"],
            [f"{SCHEMA}.accounts.account_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("issuer", "subject"),
        sa.UniqueConstraint("issuer", "subject", name="uq_principals_issuer_subject"),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_principals_account",
        "principals",
        ["account_id"],
        schema=SCHEMA,
    )


def downgrade() -> None:
    op.drop_index("ix_principals_account", table_name="principals", schema=SCHEMA)
    op.drop_table("principals", schema=SCHEMA)
    op.drop_table("accounts", schema=SCHEMA)
