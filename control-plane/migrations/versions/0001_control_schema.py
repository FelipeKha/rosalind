"""Create the control-plane schema and tables.

Revision ID: 0001_control_schema
Revises:
Create Date: 2026-12-01

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0001_control_schema"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "control"


def upgrade() -> None:
    op.execute(f'CREATE SCHEMA IF NOT EXISTS "{SCHEMA}"')

    op.create_table(
        "environments",
        sa.Column("environment_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=True),
        sa.Column("deployment_type", sa.Text(), nullable=False),
        sa.Column("postgres_cluster_id", sa.Text(), nullable=False),
        sa.Column("database_name", sa.Text(), nullable=False),
        sa.Column("region", sa.Text(), nullable=True),
        sa.Column("credentials_secret_ref", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "deployment_type IN ('rosalind', 'user_controlled', 'local')",
            name="ck_environments_deployment",
        ),
        sa.CheckConstraint(
            "status IN ('provisioning', 'active', 'suspended', 'migrating', "
            "'unavailable')",
            name="ck_environments_status",
        ),
        sa.PrimaryKeyConstraint("environment_id"),
        schema=SCHEMA,
    )

    op.create_table(
        "migration_releases",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("release_id", sa.Text(), nullable=False),
        sa.Column("manifest_digest", sa.Text(), nullable=False),
        sa.Column("migrator_image_digest", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('pending', 'running', 'succeeded', 'partial', 'failed', "
            "'cancelled')",
            name="ck_migration_releases_status",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("release_id"),
        schema=SCHEMA,
    )

    op.create_table(
        "database_migration_runs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("release_id", sa.Text(), nullable=False),
        sa.Column("environment_id", sa.Uuid(), nullable=False),
        sa.Column("service_name", sa.Text(), nullable=False),
        sa.Column("previous_revision", sa.Text(), nullable=True),
        sa.Column("target_revision", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.Column("temporal_workflow_id", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error_code", sa.Text(), nullable=True),
        sa.Column("sanitised_error_message", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('pending', 'running', 'succeeded', 'failed', 'blocked', "
            "'skipped')",
            name="ck_database_migration_runs_status",
        ),
        sa.ForeignKeyConstraint(
            ["release_id"],
            [f"{SCHEMA}.migration_releases.release_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "release_id",
            "environment_id",
            "service_name",
            name="uq_migration_run_release_env_service",
        ),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_migration_runs_release",
        "database_migration_runs",
        ["release_id"],
        schema=SCHEMA,
    )
    op.create_index(
        "ix_migration_runs_environment",
        "database_migration_runs",
        ["environment_id"],
        schema=SCHEMA,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_migration_runs_environment",
        table_name="database_migration_runs",
        schema=SCHEMA,
    )
    op.drop_index(
        "ix_migration_runs_release",
        table_name="database_migration_runs",
        schema=SCHEMA,
    )
    op.drop_table("database_migration_runs", schema=SCHEMA)
    op.drop_table("migration_releases", schema=SCHEMA)
    op.drop_table("environments", schema=SCHEMA)
    op.execute(f'DROP SCHEMA IF EXISTS "{SCHEMA}" CASCADE')
