"""Alembic environment for the control-plane database.

Supports two execution modes:

* Standalone (``alembic upgrade head``): builds an engine from the configured
  control database URL.
* Supplied connection (``config.attributes["connection"]``): the migration
  runner passes a live SQLAlchemy connection so the same session can hold the
  database advisory lock. This is the pattern every per-user service
  environment must follow; migrations must not open their own connection.

The control-plane database has its own ordinary lifecycle, so this environment
bootstraps its ``control`` schema. Per-user service environments instead rely
on environment provisioning/preflight to create their schemas.
"""

from __future__ import annotations

from alembic import context
from sqlalchemy import engine_from_config, pool, text
from sqlalchemy.engine import Connection

from rosalind_database_management.adapters.outbound.persistence.base import Base
from rosalind_database_management.config import settings

config = context.config

if not config.get_main_option("sqlalchemy.url"):
    config.set_main_option("sqlalchemy.url", settings.control_database_url)

target_metadata = Base.metadata

VERSION_SCHEMA = "control"


def run_migrations_offline() -> None:
    context.configure(
        url=config.get_main_option("sqlalchemy.url"),
        target_metadata=target_metadata,
        version_table="alembic_version",
        version_table_schema=VERSION_SCHEMA,
        include_schemas=True,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    supplied = config.attributes.get("connection")
    if supplied is not None:
        _run_with_connection(supplied)
        return

    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        _run_with_connection(connection)


def _run_with_connection(connection: Connection) -> None:
    _ensure_version_schema(connection, VERSION_SCHEMA)
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        version_table="alembic_version",
        version_table_schema=VERSION_SCHEMA,
        include_schemas=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def _ensure_version_schema(connection: Connection, schema: str) -> None:
    connection.execute(text(f'CREATE SCHEMA IF NOT EXISTS "{schema}"'))
    if connection.in_transaction():
        connection.commit()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
