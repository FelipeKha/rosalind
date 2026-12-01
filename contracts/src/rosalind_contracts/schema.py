"""Read-only table contracts shared between services.

Source-owned tables are read by Content Processing. These are column contracts,
not SQLAlchemy models: each service maps them onto its own persistence adapter
so neither service imports the other's persistence code. Cross-service foreign
keys are deliberately absent; references are validated at the application layer.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Self

from rosalind_contracts.events import ContractError

__all__ = [
    "CAPTURED_STATUS",
    "ENVIRONMENT_COLUMNS",
    "PROCESSABLE_SOURCE_STATUSES",
    "SOURCE_EMAILS_READ_COLUMNS",
    "SOURCE_EMAILS_TABLE",
    "SOURCE_SCHEMA",
    "EnvironmentRef",
    "SourceEmailRef",
    "missing_environment_columns",
    "missing_source_email_columns",
    "verify_environment_columns",
    "verify_source_email_columns",
]

SOURCE_SCHEMA = "source"
SOURCE_EMAILS_TABLE = "emails"

ENVIRONMENTS_TABLE = "environments"

#: A raw snapshot is ready for content processing only in this capture state.
CAPTURED_STATUS = "captured"

#: Trashed email content is still valid; deleted/unavailable content is not.
PROCESSABLE_SOURCE_STATUSES = frozenset({"active", "trashed"})

#: The subset of ``source.emails`` Content Processing may read. Source
#: Integration owns and may extend the table; these columns must not change
#: without a contract version bump.
SOURCE_EMAILS_READ_COLUMNS: tuple[str, ...] = (
    "id",
    "source_account_id",
    "source_email_id",
    "source_generation",
    "source_status",
    "raw_object_key",
    "raw_sha256",
    "raw_capture_status",
    "source_fingerprint",
    "subject",
)

#: The subset of the control-plane environment registry services may read.
ENVIRONMENT_COLUMNS: tuple[str, ...] = (
    "environment_id",
    "user_id",
    "deployment_type",
    "postgres_cluster_id",
    "database_name",
    "region",
    "credentials_secret_ref",
    "status",
)


@dataclass(frozen=True, slots=True)
class SourceEmailRef:
    """A read-only view of one ``source.emails`` row."""

    id: uuid.UUID
    source_account_id: uuid.UUID
    source_email_id: str
    source_generation: int
    source_status: str
    raw_object_key: str | None
    raw_sha256: str | None
    raw_capture_status: str
    source_fingerprint: str | None
    subject: str | None

    @classmethod
    def from_row(cls, row: Mapping[str, object]) -> Self:
        return cls(
            id=_uuid(row, "id"),
            source_account_id=_uuid(row, "source_account_id"),
            source_email_id=_str(row, "source_email_id"),
            source_generation=_int(row, "source_generation"),
            source_status=_str(row, "source_status"),
            raw_object_key=_optional_str(row, "raw_object_key"),
            raw_sha256=_optional_str(row, "raw_sha256"),
            raw_capture_status=_str(row, "raw_capture_status"),
            source_fingerprint=_optional_str(row, "source_fingerprint"),
            subject=_optional_str(row, "subject"),
        )

    @property
    def is_processable(self) -> bool:
        """Captured, readable and not permanently deleted."""
        return (
            self.raw_capture_status == CAPTURED_STATUS
            and bool(self.raw_object_key)
            and self.source_status in PROCESSABLE_SOURCE_STATUSES
        )


@dataclass(frozen=True, slots=True)
class EnvironmentRef:
    """A read-only view of one control-plane environment registry entry."""

    environment_id: uuid.UUID
    user_id: uuid.UUID | None
    deployment_type: str
    postgres_cluster_id: str
    database_name: str
    region: str | None
    credentials_secret_ref: str
    status: str

    @classmethod
    def from_row(cls, row: Mapping[str, object]) -> Self:
        return cls(
            environment_id=_uuid(row, "environment_id"),
            user_id=_optional_uuid(row, "user_id"),
            deployment_type=_str(row, "deployment_type"),
            postgres_cluster_id=_str(row, "postgres_cluster_id"),
            database_name=_str(row, "database_name"),
            region=_optional_str(row, "region"),
            credentials_secret_ref=_str(row, "credentials_secret_ref"),
            status=_str(row, "status"),
        )


def missing_source_email_columns(columns: Iterable[str]) -> tuple[str, ...]:
    present = set(columns)
    return tuple(name for name in SOURCE_EMAILS_READ_COLUMNS if name not in present)


def missing_environment_columns(columns: Iterable[str]) -> tuple[str, ...]:
    present = set(columns)
    return tuple(name for name in ENVIRONMENT_COLUMNS if name not in present)


def verify_source_email_columns(columns: Iterable[str]) -> None:
    missing = missing_source_email_columns(columns)
    if missing:
        raise ContractError(
            f"{SOURCE_SCHEMA}.{SOURCE_EMAILS_TABLE} is missing contract columns: "
            + ", ".join(missing)
        )


def verify_environment_columns(columns: Iterable[str]) -> None:
    missing = missing_environment_columns(columns)
    if missing:
        raise ContractError(
            f"{ENVIRONMENTS_TABLE} is missing contract columns: " + ", ".join(missing)
        )


def _str(row: Mapping[str, object], key: str) -> str:
    value = row.get(key)
    if not isinstance(value, str) or not value:
        raise ContractError(f"{key!r} must be a non-empty string")
    return value


def _optional_str(row: Mapping[str, object], key: str) -> str | None:
    value = row.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise ContractError(f"{key!r} must be a string or null")
    return value


def _int(row: Mapping[str, object], key: str) -> int:
    value = row.get(key)
    if isinstance(value, bool) or not isinstance(value, int):
        raise ContractError(f"{key!r} must be an integer")
    return value


def _uuid(row: Mapping[str, object], key: str) -> uuid.UUID:
    value = row.get(key)
    return _parse_uuid(value, key)


def _optional_uuid(row: Mapping[str, object], key: str) -> uuid.UUID | None:
    value = row.get(key)
    if value is None:
        return None
    return _parse_uuid(value, key)


def _parse_uuid(value: object, key: str) -> uuid.UUID:
    if isinstance(value, uuid.UUID):
        return value
    if isinstance(value, str):
        try:
            return uuid.UUID(value)
        except ValueError as exc:
            raise ContractError(f"{key!r} must be a UUID") from exc
    raise ContractError(f"{key!r} must be a UUID")
