"""Add the chosen mail address to control.principals.

Revision ID: 0005_principal_mail_address
Revises: 0004_mail_environments
Create Date: 2026-12-04

The chosen address is captured from the Keycloak ``preferred_username`` claim on
first login. It is provisioning metadata, not identity: accounts remain keyed by
``(issuer, subject)``.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005_principal_mail_address"
down_revision: str | None = "0004_mail_environments"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "control"


def upgrade() -> None:
    op.add_column(
        "principals",
        sa.Column("mail_address", sa.Text(), nullable=True),
        schema=SCHEMA,
    )
    op.create_index(
        "uq_principals_mail_address",
        "principals",
        ["mail_address"],
        unique=True,
        schema=SCHEMA,
        postgresql_where=sa.text("mail_address IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index(
        "uq_principals_mail_address",
        table_name="principals",
        schema=SCHEMA,
    )
    op.drop_column("principals", "mail_address", schema=SCHEMA)
