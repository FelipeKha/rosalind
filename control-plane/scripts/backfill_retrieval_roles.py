"""Backfill the per-environment online-retrieval database role.

Existing environments were provisioned before the ``retrieval`` workload existed.
This script is idempotent: it creates (or rotates) only the retrieval role and
its grants, leaving the other service roles untouched.

Run after ``alembic upgrade head``:

    uv run python scripts/backfill_retrieval_roles.py
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from dataclasses import dataclass

from sqlalchemy import create_engine, text

from rosalind_control_plane.composition import build_service_role_provisioner
from rosalind_control_plane.config import settings

__all__ = ["EnvironmentRow", "main", "select_environments"]


@dataclass(frozen=True, slots=True)
class EnvironmentRow:
    environment_id: uuid.UUID
    database_name: str


def select_environments(control_database_url: str) -> Iterable[EnvironmentRow]:
    engine = create_engine(control_database_url)
    try:
        with engine.connect() as connection:
            rows = (
                connection.execute(
                    text(
                        "SELECT environment_id, database_name "
                        "FROM control.environments "
                        "WHERE status <> 'deleted' "
                        "ORDER BY created_at"
                    )
                )
                .mappings()
                .all()
            )
    finally:
        engine.dispose()
    for row in rows:
        yield EnvironmentRow(
            environment_id=uuid.UUID(str(row["environment_id"])),
            database_name=str(row["database_name"]),
        )


def main() -> int:
    provisioner = build_service_role_provisioner(settings)
    count = 0
    for environment in select_environments(settings.control_database_url):
        provisioner.provision_service(
            environment_id=environment.environment_id,
            database_name=environment.database_name,
            service="retrieval",
        )
        count += 1
    print(f"provisioned retrieval role for {count} environment(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
