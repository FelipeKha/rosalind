"""SQLAlchemy models for the control-plane database (``control`` schema).

These tables hold orchestration metadata only: environment routing, immutable
release records and per-database migration run status. They never hold user
content, credentials or connection strings.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from rosalind_database_management.adapters.outbound.persistence.base import (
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
    "unavailable",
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
        {"schema": SCHEMA},
    )

    issuer: Mapped[str] = mapped_column(Text, primary_key=True)
    subject: Mapped[str] = mapped_column(Text, primary_key=True)
    account_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey(f"{SCHEMA}.accounts.account_id", ondelete="CASCADE"),
        nullable=False,
    )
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
