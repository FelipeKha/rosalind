"""Service configuration (``ROSALIND_CP_*``, optional local ``.env``)."""

from __future__ import annotations

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="ROSALIND_CP_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    log_level: str = "INFO"
    log_format: str = "console"

    metrics_enabled: bool = False
    metrics_port: int = 9102

    # Per-user data environments.
    database_admin_url: str = (
        "postgresql+psycopg://rosalind:rosalind@localhost:5432/postgres"
    )
    control_database_url: str = (
        "postgresql+psycopg://rosalind:rosalind@localhost:5432/rosalind_control"
    )
    environment_database_prefix: str = "rosalind_env_"
    database_credential_mode: str = "admin"
    secret_root: str = str(Path.home() / ".rosalind" / "secrets")

    # Object storage where raw message snapshots live (read-only here).
    s3_bucket: str = "rosalind"
    s3_endpoint: str = "http://localhost:8333"
    s3_access_key: str = "rosalind"
    s3_secret_key: str = "rosalind"
    s3_region: str = "us-east-1"

    # Extraction limits (untrusted input).
    max_message_bytes: int = 50 * 1024 * 1024
    max_extracted_text_chars: int = 1_000_000
    attachment_max_bytes: int = 50 * 1024 * 1024
    attachment_timeout_seconds: float = 120.0

    # Temporal.
    temporal_address: str = "127.0.0.1:7233"
    temporal_namespace: str = "default"
    temporal_task_queue: str = "content-processing"
    indexing_task_queue: str = "indexing"
    content_ready_workflow_type: str = "IndexContentWorkflow"
    delete_indexed_resource_workflow_type: str = "DeleteIndexedResourceWorkflow"

    # Outbox dispatch: bounded retries with exponential backoff, then quarantine.
    outbox_batch_limit: int = 100
    outbox_max_attempts: int = 10
    outbox_retry_base_seconds: float = 5.0
    outbox_retry_max_seconds: float = 3600.0
    outbox_lease_seconds: float = 120.0


settings = Settings()
