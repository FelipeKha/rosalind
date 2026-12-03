"""Add account lifecycle status to control.accounts.

Revision ID: 0003_account_status
Revises: 0002_control_principals
Create Date: 2026-12-02

Keycloak authenticates a principal; the Rosalind account still needs its own
lifecycle state so a suspended or deleted account is denied even while an
already-issued access token is still valid.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003_account_status"
down_revision: str | None = "0002_control_principals"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "control"


def upgrade() -> None:
    op.add_column(
        "accounts",
        sa.Column(
            "status",
            sa.Text(),
            nullable=False,
            server_default="active",
        ),
        schema=SCHEMA,
    )
    op.add_column(
        "accounts",
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        schema=SCHEMA,
    )
    op.create_check_constraint(
        "ck_accounts_status",
        "accounts",
        "status IN ('active', 'suspended', 'deleted')",
        schema=SCHEMA,
    )


def downgrade() -> None:
    op.drop_constraint("ck_accounts_status", "accounts", type_="check", schema=SCHEMA)
    op.drop_column("accounts", "updated_at", schema=SCHEMA)
    op.drop_column("accounts", "status", schema=SCHEMA)
