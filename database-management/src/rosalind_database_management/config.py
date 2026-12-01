"""Service configuration.

All settings are environment-driven (``ROSALIND_DB_*``) with an optional local
``.env`` file. Database credentials are supplied through connection URLs from
the environment; secret values are never persisted in the control plane.
"""

from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="ROSALIND_DB_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    log_level: str = "INFO"
    log_format: str = "console"

    # Control-plane database: environment registry, releases, run records.
    control_database_url: str = (
        "postgresql+psycopg://rosalind:rosalind@localhost:5432/rosalind_control"
    )

    # Administrative connection used to provision per-user databases.
    database_admin_url: str = (
        "postgresql+psycopg://rosalind:rosalind@localhost:5432/postgres"
    )
    environment_database_prefix: str = "rosalind_env_"

    # Root of the bundled per-service migration environments in the migrator
    # image (``<catalog_root>/<component_key>``).
    catalog_root: str = "/app/migrations"

    # How long a migration runner waits for the per-database advisory lock.
    migration_lock_timeout_seconds: float = 30.0

    # Temporal orchestrator (shared cluster; not the schema source of truth).
    temporal_address: str = "127.0.0.1:7233"
    temporal_namespace: str = "default"
    temporal_task_queue: str = "migrations"


settings = Settings()
