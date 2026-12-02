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
from datetime import datetime
from typing import Self, cast

from rosalind_contracts.events import ContractError

__all__ = [
    "CAPTURED_STATUS",
    "CONTENT_SCHEMA",
    "ENVIRONMENT_COLUMNS",
    "INDEXING_ATTACHMENT_COLUMNS",
    "INDEXING_CHUNK_RETRIEVAL_COLUMNS",
    "INDEXING_EMBEDDING_COLUMNS",
    "INDEXING_EMBEDDING_PROFILE_COLUMNS",
    "INDEXING_EXTRACTED_CONTENT_COLUMNS",
    "INDEXING_SOURCE_EMAIL_COLUMNS",
    "PROCESSABLE_SOURCE_STATUSES",
    "SOURCE_EMAILS_READ_COLUMNS",
    "SOURCE_EMAILS_RETRIEVAL_COLUMNS",
    "SOURCE_EMAILS_TABLE",
    "SOURCE_SCHEMA",
    "AttachmentRef",
    "EnvironmentRef",
    "IndexableContentRef",
    "IndexingSourceEmailRef",
    "SourceEmailRef",
    "SourceParticipant",
    "missing_attachment_columns",
    "missing_environment_columns",
    "missing_extracted_content_columns",
    "missing_indexing_chunk_retrieval_columns",
    "missing_indexing_embedding_columns",
    "missing_indexing_source_email_columns",
    "missing_source_email_columns",
    "missing_source_email_retrieval_columns",
    "verify_attachment_columns",
    "verify_environment_columns",
    "verify_extracted_content_columns",
    "verify_indexing_chunk_retrieval_columns",
    "verify_indexing_embedding_columns",
    "verify_indexing_source_email_columns",
    "verify_source_email_columns",
    "verify_source_email_retrieval_columns",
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

#: The subset of ``source.emails`` the Indexing Service may read. This is a
#: superset of Content Processing's view: indexing needs the prefix metadata
#: (subject, timestamps, participants) that the extraction event does not carry.
INDEXING_SOURCE_EMAIL_COLUMNS: tuple[str, ...] = (
    "id",
    "source_account_id",
    "source_email_id",
    "source_generation",
    "source_status",
    "subject",
    "sent_at",
    "received_at",
    "has_attachment",
    "participants",
    "keywords",
)

CONTENT_SCHEMA = "content"

#: The subset of ``content.extracted_contents`` the Indexing Service may read.
INDEXING_EXTRACTED_CONTENT_COLUMNS: tuple[str, ...] = (
    "id",
    "resource_id",
    "source_generation",
    "content_kind",
    "attachment_id",
    "extracted_content_hash",
    "normalised_text",
    "is_active",
)

#: The subset of ``content.attachments`` the Indexing Service may read.
INDEXING_ATTACHMENT_COLUMNS: tuple[str, ...] = (
    "id",
    "resource_id",
    "source_generation",
    "filename",
    "detected_mime",
    "page_count",
    "truncated",
)

#: The subset of ``source.emails`` the Retrieval Service may read. It needs
#: lifecycle state, thread identity and display metadata in addition to what
#: indexing reads.
SOURCE_EMAILS_RETRIEVAL_COLUMNS: tuple[str, ...] = (
    "id",
    "source_account_id",
    "source_generation",
    "source_status",
    "deleted_at",
    "source_thread_id",
    "subject",
    "sent_at",
    "received_at",
    "has_attachment",
    "participants",
    "keywords",
)

#: The subset of ``indexing.chunks`` the Retrieval Service may read.
INDEXING_CHUNK_RETRIEVAL_COLUMNS: tuple[str, ...] = (
    "id",
    "resource_id",
    "resource_type",
    "source_account_id",
    "content_id",
    "source_generation",
    "chunk_kind",
    "attachment_id",
    "chunking_profile_id",
    "seq",
    "text",
    "text_for_index",
    "text_sha256",
    "token_count",
    "language",
    "provenance",
    "sent_at",
    "sender_handle",
    "recipient_handles",
    "participant_handles",
    "direction",
    "has_attachment",
    "is_trash_or_spam",
    "tags",
)

#: The subset of ``indexing.embeddings`` and ``indexing.embedding_profiles``
#: the Retrieval Service may read.
INDEXING_EMBEDDING_COLUMNS: tuple[str, ...] = (
    "id",
    "chunk_id",
    "embedding_profile_id",
    "vector",
    "text_sha256",
)

INDEXING_EMBEDDING_PROFILE_COLUMNS: tuple[str, ...] = (
    "id",
    "name",
    "model_name",
    "model_revision",
    "dimensions",
    "dtype",
    "distance_metric",
    "normalization",
    "status",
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
class SourceParticipant:
    """One address entry from ``source.emails.participants``."""

    role: str
    name: str | None
    address: str
    seq: int

    @classmethod
    def from_row(cls, row: Mapping[str, object]) -> Self:
        return cls(
            role=_str(row, "role"),
            name=_optional_str(row, "name"),
            address=_str(row, "address"),
            seq=_int(row, "seq"),
        )

    @property
    def display(self) -> str:
        return f"{self.name} <{self.address}>" if self.name else self.address


@dataclass(frozen=True, slots=True)
class IndexingSourceEmailRef:
    """A read-only view of one ``source.emails`` row for chunk metadata."""

    id: uuid.UUID
    source_account_id: uuid.UUID
    source_email_id: str
    source_generation: int
    source_status: str
    subject: str | None
    sent_at: datetime | None
    received_at: datetime | None
    has_attachment: bool
    participants: tuple[SourceParticipant, ...]
    keywords: Mapping[str, object]

    @classmethod
    def from_row(cls, row: Mapping[str, object]) -> Self:
        return cls(
            id=_uuid(row, "id"),
            source_account_id=_uuid(row, "source_account_id"),
            source_email_id=_str(row, "source_email_id"),
            source_generation=_int(row, "source_generation"),
            source_status=_str(row, "source_status"),
            subject=_optional_str(row, "subject"),
            sent_at=_optional_datetime(row, "sent_at"),
            received_at=_optional_datetime(row, "received_at"),
            has_attachment=_bool(row, "has_attachment"),
            participants=_participants(row, "participants"),
            keywords=_mapping(row, "keywords"),
        )

    @property
    def is_indexable(self) -> bool:
        return self.source_status in PROCESSABLE_SOURCE_STATUSES

    def senders(self) -> tuple[SourceParticipant, ...]:
        return tuple(
            participant
            for participant in self.participants
            if participant.role in ("sender", "from")
        )

    def recipients(self) -> tuple[SourceParticipant, ...]:
        return tuple(
            participant
            for participant in self.participants
            if participant.role in ("to", "cc", "bcc")
        )


@dataclass(frozen=True, slots=True)
class IndexableContentRef:
    """A read-only view of one ``content.extracted_contents`` row."""

    id: uuid.UUID
    resource_id: uuid.UUID
    source_generation: int
    content_kind: str
    attachment_id: uuid.UUID | None
    extracted_content_hash: str
    normalised_text: str | None
    is_active: bool

    @classmethod
    def from_row(cls, row: Mapping[str, object]) -> Self:
        return cls(
            id=_uuid(row, "id"),
            resource_id=_uuid(row, "resource_id"),
            source_generation=_int(row, "source_generation"),
            content_kind=_str(row, "content_kind"),
            attachment_id=_optional_uuid(row, "attachment_id"),
            extracted_content_hash=_str(row, "extracted_content_hash"),
            normalised_text=_optional_str(row, "normalised_text"),
            is_active=_bool(row, "is_active"),
        )


@dataclass(frozen=True, slots=True)
class AttachmentRef:
    """A read-only view of one ``content.attachments`` row for prefix metadata."""

    id: uuid.UUID
    resource_id: uuid.UUID
    source_generation: int
    filename: str | None
    detected_mime: str | None
    page_count: int | None
    truncated: bool

    @classmethod
    def from_row(cls, row: Mapping[str, object]) -> Self:
        return cls(
            id=_uuid(row, "id"),
            resource_id=_uuid(row, "resource_id"),
            source_generation=_int(row, "source_generation"),
            filename=_optional_str(row, "filename"),
            detected_mime=_optional_str(row, "detected_mime"),
            page_count=_optional_int(row, "page_count"),
            truncated=_bool(row, "truncated"),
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


def missing_indexing_source_email_columns(
    columns: Iterable[str],
) -> tuple[str, ...]:
    present = set(columns)
    return tuple(name for name in INDEXING_SOURCE_EMAIL_COLUMNS if name not in present)


def missing_extracted_content_columns(columns: Iterable[str]) -> tuple[str, ...]:
    present = set(columns)
    return tuple(
        name for name in INDEXING_EXTRACTED_CONTENT_COLUMNS if name not in present
    )


def missing_attachment_columns(columns: Iterable[str]) -> tuple[str, ...]:
    present = set(columns)
    return tuple(name for name in INDEXING_ATTACHMENT_COLUMNS if name not in present)


def verify_indexing_source_email_columns(columns: Iterable[str]) -> None:
    missing = missing_indexing_source_email_columns(columns)
    if missing:
        raise ContractError(
            f"{SOURCE_SCHEMA}.{SOURCE_EMAILS_TABLE} is missing indexing columns: "
            + ", ".join(missing)
        )


def verify_extracted_content_columns(columns: Iterable[str]) -> None:
    missing = missing_extracted_content_columns(columns)
    if missing:
        raise ContractError(
            f"{CONTENT_SCHEMA}.extracted_contents is missing indexing columns: "
            + ", ".join(missing)
        )


def verify_attachment_columns(columns: Iterable[str]) -> None:
    missing = missing_attachment_columns(columns)
    if missing:
        raise ContractError(
            f"{CONTENT_SCHEMA}.attachments is missing indexing columns: "
            + ", ".join(missing)
        )


def verify_source_email_columns(columns: Iterable[str]) -> None:
    missing = missing_source_email_columns(columns)
    if missing:
        raise ContractError(
            f"{SOURCE_SCHEMA}.{SOURCE_EMAILS_TABLE} is missing contract columns: "
            + ", ".join(missing)
        )


def missing_source_email_retrieval_columns(columns: Iterable[str]) -> tuple[str, ...]:
    present = set(columns)
    return tuple(
        name for name in SOURCE_EMAILS_RETRIEVAL_COLUMNS if name not in present
    )


def missing_indexing_chunk_retrieval_columns(
    columns: Iterable[str],
) -> tuple[str, ...]:
    present = set(columns)
    return tuple(
        name for name in INDEXING_CHUNK_RETRIEVAL_COLUMNS if name not in present
    )


def missing_indexing_embedding_columns(columns: Iterable[str]) -> tuple[str, ...]:
    present = set(columns)
    return tuple(name for name in INDEXING_EMBEDDING_COLUMNS if name not in present)


def verify_source_email_retrieval_columns(columns: Iterable[str]) -> None:
    missing = missing_source_email_retrieval_columns(columns)
    if missing:
        raise ContractError(
            f"{SOURCE_SCHEMA}.{SOURCE_EMAILS_TABLE} is missing retrieval columns: "
            + ", ".join(missing)
        )


def verify_indexing_chunk_retrieval_columns(columns: Iterable[str]) -> None:
    missing = missing_indexing_chunk_retrieval_columns(columns)
    if missing:
        raise ContractError(
            "indexing.chunks is missing retrieval columns: " + ", ".join(missing)
        )


def verify_indexing_embedding_columns(columns: Iterable[str]) -> None:
    missing = missing_indexing_embedding_columns(columns)
    if missing:
        raise ContractError(
            "indexing.embeddings is missing retrieval columns: " + ", ".join(missing)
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


def _optional_int(row: Mapping[str, object], key: str) -> int | None:
    value = row.get(key)
    if value is None:
        return None
    return _int(row, key)


def _bool(row: Mapping[str, object], key: str) -> bool:
    value = row.get(key)
    if not isinstance(value, bool):
        raise ContractError(f"{key!r} must be a boolean")
    return value


def _optional_datetime(row: Mapping[str, object], key: str) -> datetime | None:
    value = row.get(key)
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    raise ContractError(f"{key!r} must be a datetime or null")


def _participants(row: Mapping[str, object], key: str) -> tuple[SourceParticipant, ...]:
    value = row.get(key)
    if value is None:
        return ()
    if not isinstance(value, list):
        raise ContractError(f"{key!r} must be a list")
    participants: list[SourceParticipant] = []
    for item in value:
        if not isinstance(item, Mapping):
            raise ContractError(f"{key!r} entries must be objects")
        participants.append(
            SourceParticipant.from_row(cast(Mapping[str, object], item))
        )
    return tuple(participants)


def _mapping(row: Mapping[str, object], key: str) -> Mapping[str, object]:
    value = row.get(key)
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise ContractError(f"{key!r} must be an object")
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
