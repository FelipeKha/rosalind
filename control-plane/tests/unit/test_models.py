from __future__ import annotations

from sqlalchemy import Table, UniqueConstraint

from rosalind_control_plane.adapters.outbound.persistence import (
    DatabaseMigrationRun,
    Environment,
    MigrationRelease,
    Principal,
)


def test_models_live_in_control_schema() -> None:
    assert Environment.__table__.schema == "control"
    assert MigrationRelease.__table__.schema == "control"
    assert DatabaseMigrationRun.__table__.schema == "control"
    assert Principal.__table__.schema == "control"


def test_control_table_names() -> None:
    assert Environment.__tablename__ == "environments"
    assert MigrationRelease.__tablename__ == "migration_releases"
    assert DatabaseMigrationRun.__tablename__ == "database_migration_runs"
    assert Principal.__tablename__ == "principals"


def test_principal_stores_the_chosen_mail_address() -> None:
    assert "mail_address" in Principal.__table__.columns


def test_migration_run_uniqueness() -> None:
    table = DatabaseMigrationRun.__table__
    assert isinstance(table, Table)
    unique = {
        constraint.name
        for constraint in table.constraints
        if isinstance(constraint, UniqueConstraint)
    }
    assert "uq_migration_run_release_env_service" in unique


def test_no_secret_values_columns() -> None:
    # The registry stores a secret reference, never a credential value.
    columns = set(Environment.__table__.columns.keys())
    assert "credentials_secret_ref" in columns
    assert "password" not in columns
    assert "connection_string" not in columns
