"""SQLAlchemy models for the control-plane database (``control`` schema).

These tables hold orchestration metadata only: environment routing, immutable
release records and per-database migration run status. They never hold user
content, credentials or connection strings.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from rosalind_control_plane.adapters.outbound.persistence.base import (
    Base,
    utcnow,
)

SCHEMA = "control"

_DEPLOYMENT_TYPES = ("rosalind", "user_controlled", "local")
_ENVIRONMENT_STATUSES = (
    "provisioning",
    "active",
    "suspended",
    "migrating",
    "deleting",
    "deleted",
    "unavailable",
)
_SERVICE_ROLES = (
    "source_integration",
    "content_processing",
    "indexing",
    "retrieval",
    "reconciliation",
    "schema_migrator",
)
_RELEASE_STATUSES = (
    "pending",
    "running",
    "succeeded",
    "partial",
    "failed",
    "cancelled",
)
_RUN_STATUSES = ("pending", "running", "succeeded", "failed", "blocked", "skipped")
_MAIL_ENVIRONMENT_STATUSES = (
    "requested",
    "provisioning",
    "ready",
    "suspended",
    "deleting",
    "deleted",
    "failed",
)
_RUNTIME_TYPES = ("docker",)
_CONNECTOR_GRANT_STATUSES = ("pending", "active", "revoked", "expired")


def _in_check(column: str, values: tuple[str, ...], name: str) -> CheckConstraint:
    rendered = ", ".join(f"'{value}'" for value in values)
    return CheckConstraint(f"{column} IN ({rendered})", name=name)


class Account(Base):
    """A Rosalind product account.

    Keycloak authenticates the human; this table is only the local product
    identity that environments and principals reference. It holds no
    credentials and never stores profile data.
    """

    __tablename__ = "accounts"
    __table_args__ = ({"schema": SCHEMA},)

    account_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid.uuid4
    )
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="active", server_default="active"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


class Principal(Base):
    """Maps a validated Keycloak ``(issuer, subject)`` to a Rosalind account.

    This is routing/authorization metadata, not an authentication store:
    Rosalind never issues credentials or stores passwords. A row is created
    just in time on the first validated token.
    """

    __tablename__ = "principals"
    __table_args__ = (
        UniqueConstraint("issuer", "subject", name="uq_principals_issuer_subject"),
        Index("ix_principals_account", "account_id"),
        Index(
            "uq_principals_mail_address",
            "mail_address",
            unique=True,
            postgresql_where=text("mail_address IS NOT NULL"),
        ),
        {"schema": SCHEMA},
    )

    issuer: Mapped[str] = mapped_column(Text, primary_key=True)
    subject: Mapped[str] = mapped_column(Text, primary_key=True)
    account_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey(f"{SCHEMA}.accounts.account_id", ondelete="CASCADE"),
        nullable=False,
    )
    mail_address: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class Environment(Base):
    __tablename__ = "environments"
    __table_args__ = (
        _in_check("deployment_type", _DEPLOYMENT_TYPES, "ck_environments_deployment"),
        _in_check("status", _ENVIRONMENT_STATUSES, "ck_environments_status"),
        {"schema": SCHEMA},
    )

    environment_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    deployment_type: Mapped[str] = mapped_column(Text, nullable=False)
    postgres_cluster_id: Mapped[str] = mapped_column(Text, nullable=False)
    database_name: Mapped[str] = mapped_column(Text, nullable=False)
    region: Mapped[str | None] = mapped_column(Text, nullable=True)
    credentials_secret_ref: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


class EnvironmentServiceCredential(Base):
    """Per-service database login for one user environment.

    Only the role name and a secret-store reference are stored here; the
    password lives in the secret store. Runtime workers connect with their own
    least-privilege role, never the environment owner or cluster admin.
    """

    __tablename__ = "environment_service_credentials"
    __table_args__ = (
        _in_check("service", _SERVICE_ROLES, "ck_environment_service_credentials_role"),
        {"schema": SCHEMA},
    )

    environment_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey(f"{SCHEMA}.environments.environment_id", ondelete="CASCADE"),
        primary_key=True,
    )
    service: Mapped[str] = mapped_column(Text, primary_key=True)
    role_name: Mapped[str] = mapped_column(Text, nullable=False)
    secret_ref: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    rotated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class SourceCredential(Base):
    """A per-source-account JMAP app-password reference.

    The plaintext app password is held in the secret store; this row records the
    mailbox, the Stalwart app-password id (for rotation/revocation), and the
    opaque secret reference. Runtime workers resolve it by reference only.
    """

    __tablename__ = "source_credentials"
    __table_args__ = (
        _in_check(
            "status",
            ("active", "rotating", "revoked"),
            "ck_source_credentials_status",
        ),
        {"schema": SCHEMA},
    )

    environment_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey(f"{SCHEMA}.environments.environment_id", ondelete="CASCADE"),
        primary_key=True,
    )
    account_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    mailbox_address: Mapped[str] = mapped_column(Text, nullable=False)
    stalwart_app_password_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    secret_ref: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="active", server_default="active"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    rotated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class ConnectorGrant(Base):
    """One user-authorized external AI client connection.

    Stores owner, OAuth client, connection id, consented scopes and lifecycle
    state. It never stores access tokens, refresh tokens, secrets or content.
    """

    __tablename__ = "connector_grants"
    __table_args__ = (
        _in_check(
            "status",
            _CONNECTOR_GRANT_STATUSES,
            "ck_connector_grants_status",
        ),
        Index("ix_connector_grants_account", "account_id"),
        Index("ix_connector_grants_account_status", "account_id", "status"),
        {"schema": SCHEMA},
    )

    connection_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid.uuid4
    )
    account_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey(f"{SCHEMA}.accounts.account_id", ondelete="CASCADE"),
        nullable=False,
    )
    keycloak_subject: Mapped[str] = mapped_column(Text, nullable=False)
    oauth_client_id: Mapped[str] = mapped_column(Text, nullable=False)
    client_display_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    granted_scopes: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(
        Text, nullable=False, default="active", server_default="active"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    last_used_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    revocation_reason: Mapped[str | None] = mapped_column(Text, nullable=True)


class MigrationRelease(Base):
    __tablename__ = "migration_releases"
    __table_args__ = (
        _in_check("status", _RELEASE_STATUSES, "ck_migration_releases_status"),
        {"schema": SCHEMA},
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    release_id: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    manifest_digest: Mapped[str] = mapped_column(Text, nullable=False)
    migrator_image_digest: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class DatabaseMigrationRun(Base):
    __tablename__ = "database_migration_runs"
    __table_args__ = (
        _in_check("status", _RUN_STATUSES, "ck_database_migration_runs_status"),
        UniqueConstraint(
            "release_id",
            "environment_id",
            "service_name",
            name="uq_migration_run_release_env_service",
        ),
        Index("ix_migration_runs_release", "release_id"),
        Index("ix_migration_runs_environment", "environment_id"),
        {"schema": SCHEMA},
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    release_id: Mapped[str] = mapped_column(
        Text,
        ForeignKey(f"{SCHEMA}.migration_releases.release_id", ondelete="CASCADE"),
        nullable=False,
    )
    environment_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    service_name: Mapped[str] = mapped_column(Text, nullable=False)
    previous_revision: Mapped[str | None] = mapped_column(Text, nullable=True)
    target_revision: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    temporal_workflow_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    error_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    sanitised_error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


class MailEnvironment(Base):
    """One user's isolated mail environment (Stalwart pod + persistence).

    This table holds routing and lifecycle metadata only. Authoritative mail
    content lives in the environment's PostgreSQL database and S3 bucket; the
    control plane stores references, never credentials or message data.
    """

    __tablename__ = "mail_environments"
    __table_args__ = (
        _in_check("status", _MAIL_ENVIRONMENT_STATUSES, "ck_mail_environments_status"),
        _in_check("runtime_type", _RUNTIME_TYPES, "ck_mail_environments_runtime_type"),
        UniqueConstraint(
            "provisioning_operation_id",
            name="uq_mail_environments_operation_id",
        ),
        Index("ix_mail_environments_account", "account_id"),
        Index(
            "uq_mail_environments_account_live",
            "account_id",
            unique=True,
            postgresql_where=text("status <> 'deleted'"),
        ),
        {"schema": SCHEMA},
    )

    environment_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, primary_key=True, default=uuid.uuid4
    )
    account_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey(f"{SCHEMA}.accounts.account_id", ondelete="CASCADE"),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(Text, nullable=False, default="requested")
    runtime_type: Mapped[str] = mapped_column(Text, nullable=False, default="docker")
    runtime_ref: Mapped[str | None] = mapped_column(Text, nullable=True)
    private_endpoint: Mapped[str | None] = mapped_column(Text, nullable=True)
    lmtp_host: Mapped[str | None] = mapped_column(Text, nullable=True)
    lmtp_port: Mapped[int | None] = mapped_column(Integer, nullable=True)
    volume_ref: Mapped[str | None] = mapped_column(Text, nullable=True)
    postgres_cluster_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    database_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    database_secret_ref: Mapped[str | None] = mapped_column(Text, nullable=True)
    s3_bucket: Mapped[str | None] = mapped_column(Text, nullable=True)
    s3_secret_ref: Mapped[str | None] = mapped_column(Text, nullable=True)
    object_prefix: Mapped[str | None] = mapped_column(Text, nullable=True)
    config_ref: Mapped[str | None] = mapped_column(Text, nullable=True)
    config_version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    provisioning_operation_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_readiness_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_readiness_ok: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    failure_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    failure_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


class MailRelayCredential(Base):
    """Submission credential verifier for one mail environment.

    Only a salted verifier is stored here; the plaintext password is written to
    the secret store and handed to the environment during provisioning. The
    egress SASL backend reads this table through a least-privilege role.
    """

    __tablename__ = "mail_relay_credentials"
    __table_args__ = (
        Index("ix_mail_relay_credentials_username", "username", unique=True),
        {"schema": SCHEMA},
    )

    environment_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey(f"{SCHEMA}.mail_environments.environment_id", ondelete="CASCADE"),
        primary_key=True,
    )
    username: Mapped[str] = mapped_column(Text, nullable=False)
    password_verifier: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="active")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )
