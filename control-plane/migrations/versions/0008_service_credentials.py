"""Add per-service database credentials and delete lifecycle states.

Revision ID: 0008_service_credentials
Revises: 0007_mail_config_version
Create Date: 2026-12-10

Runtime workers must connect with a least-privilege database role scoped to one
environment and one service. This table records the role name and a secret-store
reference only; passwords never live in the control database.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008_service_credentials"
down_revision: str | None = "0007_mail_config_version"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "control"

_STATUSES = (
    "provisioning",
    "active",
    "suspended",
    "migrating",
    "deleting",
    "deleted",
    "unavailable",
)
_SERVICES = (
    "source_integration",
    "content_processing",
    "indexing",
    "reconciliation",
    "schema_migrator",
)


def upgrade() -> None:
    op.drop_constraint(
        "ck_environments_status", "environments", type_="check", schema=SCHEMA
    )
    statuses = ", ".join(f"'{value}'" for value in _STATUSES)
    op.create_check_constraint(
        "ck_environments_status",
        "environments",
        f"status IN ({statuses})",
        schema=SCHEMA,
    )

    services = ", ".join(f"'{value}'" for value in _SERVICES)
    op.create_table(
        "environment_service_credentials",
        sa.Column("environment_id", sa.Uuid(), nullable=False),
        sa.Column("service", sa.Text(), nullable=False),
        sa.Column("role_name", sa.Text(), nullable=False),
        sa.Column("secret_ref", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("rotated_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            f"service IN ({services})",
            name="ck_environment_service_credentials_role",
        ),
        sa.ForeignKeyConstraint(
            ["environment_id"],
            [f"{SCHEMA}.environments.environment_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("environment_id", "service"),
        schema=SCHEMA,
    )


def downgrade() -> None:
    op.drop_table("environment_service_credentials", schema=SCHEMA)
    op.drop_constraint(
        "ck_environments_status", "environments", type_="check", schema=SCHEMA
    )
    op.create_check_constraint(
        "ck_environments_status",
        "environments",
        "status IN ('provisioning', 'active', 'suspended', 'migrating', "
        "'unavailable')",
        schema=SCHEMA,
    )
