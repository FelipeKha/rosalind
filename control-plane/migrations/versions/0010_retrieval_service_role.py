"""Add the online Retrieval service to the per-service role registry.

Revision ID: 0010_retrieval_service_role
Revises: 0009_source_credentials
Create Date: 2026-12-11

Online retrieval connects to each user's personal database with its own
least-privilege, read-only login. This migration only widens the allowed
``service`` values; the role itself is provisioned by the control plane.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0010_retrieval_service_role"
down_revision: str | None = "0009_source_credentials"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "control"

_SERVICES = (
    "source_integration",
    "content_processing",
    "indexing",
    "retrieval",
    "reconciliation",
    "schema_migrator",
)
_PREVIOUS_SERVICES = (
    "source_integration",
    "content_processing",
    "indexing",
    "reconciliation",
    "schema_migrator",
)


def _services(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{value}'" for value in values)


def upgrade() -> None:
    op.drop_constraint(
        "ck_environment_service_credentials_role",
        "environment_service_credentials",
        type_="check",
        schema=SCHEMA,
    )
    op.create_check_constraint(
        "ck_environment_service_credentials_role",
        "environment_service_credentials",
        f"service IN ({_services(_SERVICES)})",
        schema=SCHEMA,
    )


def downgrade() -> None:
    op.execute(
        "DELETE FROM control.environment_service_credentials "
        "WHERE service = 'retrieval'"
    )
    op.drop_constraint(
        "ck_environment_service_credentials_role",
        "environment_service_credentials",
        type_="check",
        schema=SCHEMA,
    )
    op.create_check_constraint(
        "ck_environment_service_credentials_role",
        "environment_service_credentials",
        f"service IN ({_services(_PREVIOUS_SERVICES)})",
        schema=SCHEMA,
    )
