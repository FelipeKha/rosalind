"""Service configuration.

All settings are environment-driven (``ROSALIND_DB_*``) with an optional local
``.env`` file. Database credentials are supplied through connection URLs from
the environment; secret values are never persisted in the control plane.
"""

from __future__ import annotations

from pathlib import Path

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
    # Shared object storage bucket used by per-user RAG data environments.
    environment_s3_bucket: str = "rosalind"
    environment_s3_endpoint: str = "http://localhost:8333"
    environment_s3_access_key: str = "rosalind"
    environment_s3_secret_key: str = "rosalind"
    environment_s3_region: str = "us-east-1"

    # How long a migration runner waits for the per-database advisory lock.
    migration_lock_timeout_seconds: float = 30.0

    # Temporal orchestrator (shared cluster; not the schema source of truth).
    temporal_address: str = "127.0.0.1:7233"
    temporal_namespace: str = "default"
    temporal_task_queue: str = "migrations"

    # Source-sync orchestration. The API starts/signals the long-running
    # SourceAccountWorkflow by type name; the source worker registers it.
    source_workflow_type: str = "SourceAccountWorkflow"
    source_task_queue: str = "source-jmap-io"
    ingestion_prepare_workflow_type: str = "PrepareIngestionWorkflow"
    sync_poll_seconds: int = 300

    # Explicit reprocessing / profile migration runs on the maintenance queue.
    reprocess_workflow_type: str = "ReprocessEnvironmentWorkflow"
    maintenance_task_queue: str = "maintenance"

    # Mail environments: one Stalwart pod per user, backed by a dedicated
    # PostgreSQL database and S3 bucket. The control plane stores references,
    # never credential values.
    mail_image: str = "stalwartlabs/stalwart:v1.2.2"
    mail_cli_image: str = "stalwartlabs/cli:2.0.1"
    mail_domain: str = "rosalind.test"
    mail_audience: str = "stalwart-mail"
    mail_container_prefix: str = "rosalind-mail"
    mail_gateway_container: str = "rosalind-jmap-gateway"
    # Shared SMTP edge. Ingress and egress are attached to each ready
    # environment's private network by the provisioner, exactly like the
    # gateway, so mailbox instances never need published ports.
    mail_ingress_container: str = "rosalind-postfix-ingress"
    mail_egress_container: str = "rosalind-postfix-egress"
    mail_edge_network: str = "rosalind-mail-edge"
    mail_lmtp_port: int = 24
    mail_egress_host: str = "postfix-egress"
    mail_egress_port: int = 587
    mail_probe_image: str = "python:3.14-slim"
    # Least-privilege role Postfix uses to read the routing projection and the
    # SASL verifier table. Override the password outside development.
    mail_routing_user: str = "postfix_router"
    mail_routing_password: str = "postfix_router"
    mail_config_root: str = str(Path.home() / ".rosalind" / "mail" / "config")
    # Host-visible work root for the source-credential one-shot container.
    mail_source_credential_work_root: str = str(
        Path.home() / ".rosalind" / "mail" / "credentials"
    )
    # Comma-separated CIDRs allowed to use the source app password (normally
    # the environment's gateway address range).
    mail_source_allowed_ips: str = "172.16.0.0/12"
    # Internal mail PKI used for mTLS between Postfix ingress and each
    # environment's LMTP listener. Private keys stay under this root.
    mail_pki_root: str = str(Path.home() / ".rosalind" / "mail" / "pki")
    mail_certificate_valid_days: int = 365
    mail_certificate_renew_before_days: int = 30
    mail_ingress_certificate_name: str = "postfix-ingress"
    mail_internal_certificate_name: str = "jmap-internal"
    source_integration_certificate_name: str = "source-integration"
    secret_root: str = str(Path.home() / ".rosalind" / "secrets")
    mail_database_admin_url: str = (
        "postgresql+psycopg://rosalind_mail:rosalind_mail@localhost:5433/postgres"
    )
    mail_postgres_cluster_id: str = "mail-local"
    mail_postgres_host: str = "host.docker.internal"
    mail_postgres_port: int = 5433
    mail_s3_endpoint: str = "http://host.docker.internal:8334"
    mail_s3_admin_endpoint: str = "http://localhost:8334"
    mail_s3_access_key: str = "rosalind_mail"
    mail_s3_secret_key: str = "rosalind_mail"
    mail_s3_region: str = "us-east-1"
    mail_readiness_timeout_seconds: float = 60.0
    mail_readiness_poll_seconds: float = 1.0
    mail_oneshot_timeout_seconds: float = 120.0
    mail_reconcile_interval_seconds: float = 60.0
    mail_memory_limit: str | None = None
    mail_nano_cpus: int | None = None
    mail_ca_bundle_path: str | None = str(
        Path.home() / ".rosalind" / "ca" / "rootCA.pem"
    )

    # User-facing onboarding API. It authenticates with the shared identity
    # package and starts the same Temporal workflow as the signup reconciler.
    control_api_issuer: str = "https://auth.rosalind.test/realms/rosalind"
    control_api_audience: str = "rosalind-control-api"
    control_api_scope: str = "rosalind-control-audience"
    control_api_jwks_url: str | None = None
    portal_keycloak_url: str = "https://auth.rosalind.test"
    portal_keycloak_realm: str = "rosalind"
    portal_client_id: str = "rosalind-web"
    portal_bulwark_url: str = "https://mail.rosalind.test"
    portal_mcp_url: str = "https://mcp.rosalind.test"


settings = Settings()
