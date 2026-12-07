"""Create the control-plane database if it does not already exist.

Migrations run separately (``just control-plane-migrate``). This is a bootstrap
script, not an installed CLI: the control plane has no operator CLI.
"""

from __future__ import annotations

from sqlalchemy.engine import make_url

from rosalind_control_plane.adapters.outbound.postgres_admin import (
    PostgresDatabaseAdmin,
)
from rosalind_control_plane.config import settings


def main() -> int:
    database = make_url(settings.control_database_url).database
    if not database:
        raise SystemExit("control database URL has no database name")

    admin = PostgresDatabaseAdmin(settings.database_admin_url)
    if admin.database_exists(database):
        print(f"control database {database} already exists")
        return 0

    admin.create_database(database)
    print(f"created control database {database}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
