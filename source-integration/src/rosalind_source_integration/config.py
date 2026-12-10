"""Service configuration.

All settings are environment-driven (``ROSALIND_SI_*``) with an optional local
``.env`` file. Secrets are read from the environment; they are never persisted
to the database or written to logs.
"""

from __future__ import annotations

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="ROSALIND_SI_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    log_level: str = "INFO"
    log_format: str = "console"

    # Operational metrics (counts only; never content or identifiers).
    metrics_enabled: bool = False
    metrics_port: int = 9101

    # Stalwart JMAP connection. Required when the JMAP connector is used.
    # Point this at a provisioned mail environment (or a dev fixture); there is
    # no default local stack after the static email-server retirement.
    # ``jmap_username``/``jmap_password`` should be a dedicated, read-only
    # integration credential.
    jmap_base_url: str = ""
    jmap_username: str = ""
    jmap_password: str = ""
    jmap_verify_tls: bool = True
    jmap_timeout_seconds: float = 30.0
    jmap_query_page_size: int = 100
    jmap_max_get_batch: int = 100
    jmap_max_message_bytes: int = 50 * 1024 * 1024
    # Stalwart builds session URLs from its configured public hostname. Point
    # them at the reachable connector base URL (path/query preserved).
    jmap_rewrite_session_urls: bool = True
    # ``static`` uses the development credential above. ``source_account``
    # resolves a per-source Stalwart app password reference and the internal
    # mTLS gateway URL (production).
    jmap_credential_mode: str = "static"
    internal_jmap_url: str = ""
    # mTLS client identity for the internal JMAP gateway route (source_account
    # mode). ``jmap_ca_bundle`` also verifies the gateway's server certificate.
    jmap_ca_bundle: str | None = None
    jmap_client_cert: str | None = None
    jmap_client_key: str | None = None

    # Temporal orchestrator.
    temporal_address: str = "127.0.0.1:7233"
    temporal_namespace: str = "default"
    temporal_task_queue_jmap_io: str = "source-jmap-io"
    temporal_task_queue_persistence: str = "source-persistence"
    temporal_task_queue_capture: str = "source-capture"
    temporal_task_queue_environments: str = "source-environments"

    # Downstream content-processing handoff (workflow types registered by that
    # service). The relay starts these workflows; it does not run them here.
    content_task_queue: str = "content-processing"
    process_email_workflow_type: str = "ProcessEmailWorkflow"
    delete_email_content_workflow_type: str = "DeleteEmailContentWorkflow"

    # Account sync loop tuning.
    sync_poll_seconds: int = 300
    capture_batch_limit: int = 50
    outbox_batch_limit: int = 100
    # Outbox dispatch: bounded retries with exponential backoff. Events that
    # exhaust retries or fail validation are quarantined (terminal), not retried
    # forever.
    outbox_max_attempts: int = 10
    outbox_retry_base_seconds: float = 5.0
    outbox_retry_max_seconds: float = 3600.0
    outbox_lease_seconds: float = 120.0

    # Per-user data environments.
    database_admin_url: str = (
        "postgresql+psycopg://rosalind:rosalind@localhost:5432/postgres"
    )
    control_database_url: str = (
        "postgresql+psycopg://rosalind:rosalind@localhost:5432/rosalind_control"
    )
    environment_database_prefix: str = "rosalind_env_"
    environment_object_prefix_template: str = "envs/{environment_id}"
    secret_namespace_template: str = "rosalind/env/{environment_id}"
    # ``service`` uses the per-environment, per-service login role (least
    # privilege). ``admin`` is the local-development fallback and must not be
    # used in production.
    database_credential_mode: str = "admin"
    secret_root: str = str(Path.home() / ".rosalind" / "secrets")

    # Per-environment object storage (prefixes under one bucket for local dev).
    s3_bucket: str = "rosalind"
    s3_endpoint: str = "http://localhost:8333"
    s3_access_key: str = "rosalind"
    s3_secret_key: str = "rosalind"
    s3_region: str = "us-east-1"


settings = Settings()
