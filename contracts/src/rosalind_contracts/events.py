"""Shared, versioned events between Rosalind services.

Events carry identifiers, references, hashes and counts only. They must never
contain message bodies, addresses, raw MIME, attachment bytes, embeddings,
credentials or tokens — this package has no I/O and no dependency beyond the
standard library, so it cannot accidentally pull content into a workflow.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Self, cast

from rosalind_contracts.versions import EVENT_SCHEMA_VERSION

__all__ = [
    "AccountDisconnected",
    "ContentProcessingFailed",
    "ContentReady",
    "ContentResourceDeleted",
    "ContractError",
    "DecodedEvent",
    "EVENT_PAYLOAD_DECODERS",
    "EmailDestroyed",
    "EventEnvelope",
    "EventPayload",
    "EventType",
    "IndexingCompleted",
    "MailboxMembershipChanged",
    "MetadataChanged",
    "RawCaptured",
    "SUPPORTED_EVENT_VERSIONS",
    "UnsupportedEventError",
    "build_event",
    "decode_event",
    "decode_payload",
    "encode_event",
]


class ContractError(ValueError):
    """A shared contract value is malformed."""


class UnsupportedEventError(ContractError):
    """The event type or schema version is not known to this package."""


class EventType(StrEnum):
    SOURCE_EMAIL_RAW_CAPTURED = "source.email.raw_captured"
    SOURCE_EMAIL_METADATA_CHANGED = "source.email.metadata_changed"
    SOURCE_EMAIL_MAILBOX_MEMBERSHIP_CHANGED = "source.email.mailbox_membership_changed"
    SOURCE_EMAIL_DESTROYED = "source.email.destroyed"
    SOURCE_ACCOUNT_DISCONNECTED = "source.account.disconnected"
    CONTENT_READY = "content.ready"
    CONTENT_PROCESSING_FAILED = "content.processing_failed"
    CONTENT_RESOURCE_DELETED = "content.resource.deleted"
    INDEXING_COMPLETED = "indexing.completed"


@dataclass(frozen=True, slots=True)
class EventEnvelope:
    """Routing header shared by every event.

    ``payload`` stays a mapping on the wire; use :func:`decode_payload` (or
    :func:`decode_event`) to obtain the typed payload.
    """

    event_id: uuid.UUID
    event_type: EventType
    schema_version: int
    environment_id: uuid.UUID
    occurred_at: datetime
    source_account_id: uuid.UUID | None
    resource_id: uuid.UUID | None
    payload: Mapping[str, object]

    def to_dict(self) -> dict[str, object]:
        return {
            "event_id": str(self.event_id),
            "event_type": self.event_type.value,
            "schema_version": self.schema_version,
            "environment_id": str(self.environment_id),
            "occurred_at": _format_datetime(self.occurred_at),
            "source_account_id": _encode_optional_uuid(self.source_account_id),
            "resource_id": _encode_optional_uuid(self.resource_id),
            "payload": dict(self.payload),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> Self:
        data = _as_mapping(data, "event")
        event_type = _parse_event_type(data.get("event_type"))
        schema_version = _require_int(data, "schema_version")
        if schema_version not in _versions_for(event_type):
            raise UnsupportedEventError(
                f"unsupported schema_version {schema_version} for {event_type.value}"
            )
        return cls(
            event_id=_require_uuid(data, "event_id"),
            event_type=event_type,
            schema_version=schema_version,
            environment_id=_require_uuid(data, "environment_id"),
            occurred_at=_require_datetime(data, "occurred_at"),
            source_account_id=_optional_uuid(data, "source_account_id"),
            resource_id=_optional_uuid(data, "resource_id"),
            payload=_as_mapping(data.get("payload", {}), "payload"),
        )


@dataclass(frozen=True, slots=True)
class DecodedEvent:
    envelope: EventEnvelope
    payload: EventPayload


@dataclass(frozen=True, slots=True)
class RawCaptured:
    """A durable raw ``.eml`` snapshot is available for content processing."""

    source_object_id: str
    source_generation: int
    raw_object_key: str
    source_content_hash: str
    raw_size_bytes: int

    def to_dict(self) -> dict[str, object]:
        return {
            "source_object_id": self.source_object_id,
            "source_generation": self.source_generation,
            "raw_object_key": self.raw_object_key,
            "source_content_hash": self.source_content_hash,
            "raw_size_bytes": self.raw_size_bytes,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> Self:
        return cls(
            source_object_id=_require_str(data, "source_object_id"),
            source_generation=_require_int(data, "source_generation"),
            raw_object_key=_require_str(data, "raw_object_key"),
            source_content_hash=_require_str(data, "source_content_hash"),
            raw_size_bytes=_require_int(data, "raw_size_bytes"),
        )


@dataclass(frozen=True, slots=True)
class MetadataChanged:
    changed_fields: tuple[str, ...]

    def to_dict(self) -> dict[str, object]:
        return {"changed_fields": list(self.changed_fields)}

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> Self:
        return cls(changed_fields=_str_tuple(data, "changed_fields"))


@dataclass(frozen=True, slots=True)
class MailboxMembershipChanged:
    changed_mailbox_count: int

    def to_dict(self) -> dict[str, object]:
        return {"changed_mailbox_count": self.changed_mailbox_count}

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> Self:
        return cls(changed_mailbox_count=_require_int(data, "changed_mailbox_count"))


@dataclass(frozen=True, slots=True)
class EmailDestroyed:
    source_object_id: str
    source_generation: int
    reason: str

    def to_dict(self) -> dict[str, object]:
        return {
            "source_object_id": self.source_object_id,
            "source_generation": self.source_generation,
            "reason": self.reason,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> Self:
        return cls(
            source_object_id=_require_str(data, "source_object_id"),
            source_generation=_require_int(data, "source_generation"),
            reason=_require_str(data, "reason"),
        )


@dataclass(frozen=True, slots=True)
class AccountDisconnected:
    reason: str

    def to_dict(self) -> dict[str, object]:
        return {"reason": self.reason}

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> Self:
        return cls(reason=_require_str(data, "reason"))


@dataclass(frozen=True, slots=True)
class ContentReady:
    """One extracted representation is persisted and ready for indexing."""

    source_generation: int
    content_kind: str
    attachment_id: uuid.UUID | None
    extracted_content_id: uuid.UUID
    extracted_content_hash: str
    profile_version: str

    def to_dict(self) -> dict[str, object]:
        return {
            "source_generation": self.source_generation,
            "content_kind": self.content_kind,
            "attachment_id": _encode_optional_uuid(self.attachment_id),
            "extracted_content_id": str(self.extracted_content_id),
            "extracted_content_hash": self.extracted_content_hash,
            "profile_version": self.profile_version,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> Self:
        return cls(
            source_generation=_require_int(data, "source_generation"),
            content_kind=_require_str(data, "content_kind"),
            attachment_id=_optional_uuid(data, "attachment_id"),
            extracted_content_id=_require_uuid(data, "extracted_content_id"),
            extracted_content_hash=_require_str(data, "extracted_content_hash"),
            profile_version=_require_str(data, "profile_version"),
        )


@dataclass(frozen=True, slots=True)
class ContentProcessingFailed:
    source_generation: int
    status: str
    error_category: str
    attempt_count: int
    terminal: bool

    def to_dict(self) -> dict[str, object]:
        return {
            "source_generation": self.source_generation,
            "status": self.status,
            "error_category": self.error_category,
            "attempt_count": self.attempt_count,
            "terminal": self.terminal,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> Self:
        return cls(
            source_generation=_require_int(data, "source_generation"),
            status=_require_str(data, "status"),
            error_category=_require_str(data, "error_category"),
            attempt_count=_require_int(data, "attempt_count"),
            terminal=_require_bool(data, "terminal"),
        )


@dataclass(frozen=True, slots=True)
class ContentResourceDeleted:
    source_generation: int
    purge_status: str

    def to_dict(self) -> dict[str, object]:
        return {
            "source_generation": self.source_generation,
            "purge_status": self.purge_status,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> Self:
        return cls(
            source_generation=_require_int(data, "source_generation"),
            purge_status=_require_str(data, "purge_status"),
        )


@dataclass(frozen=True, slots=True)
class IndexingCompleted:
    """One extracted representation has durable chunks and embeddings."""

    source_generation: int
    content_kind: str
    attachment_id: uuid.UUID | None
    extracted_content_id: uuid.UUID
    chunking_profile_id: uuid.UUID
    embedding_profile_id: uuid.UUID
    chunk_count: int

    def to_dict(self) -> dict[str, object]:
        return {
            "source_generation": self.source_generation,
            "content_kind": self.content_kind,
            "attachment_id": _encode_optional_uuid(self.attachment_id),
            "extracted_content_id": str(self.extracted_content_id),
            "chunking_profile_id": str(self.chunking_profile_id),
            "embedding_profile_id": str(self.embedding_profile_id),
            "chunk_count": self.chunk_count,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> Self:
        return cls(
            source_generation=_require_int(data, "source_generation"),
            content_kind=_require_str(data, "content_kind"),
            attachment_id=_optional_uuid(data, "attachment_id"),
            extracted_content_id=_require_uuid(data, "extracted_content_id"),
            chunking_profile_id=_require_uuid(data, "chunking_profile_id"),
            embedding_profile_id=_require_uuid(data, "embedding_profile_id"),
            chunk_count=_require_int(data, "chunk_count"),
        )


EventPayload = (
    RawCaptured
    | MetadataChanged
    | MailboxMembershipChanged
    | EmailDestroyed
    | AccountDisconnected
    | ContentReady
    | ContentProcessingFailed
    | ContentResourceDeleted
    | IndexingCompleted
)

PayloadDecoder = Callable[[Mapping[str, object]], EventPayload]

EVENT_PAYLOAD_DECODERS: dict[EventType, dict[int, PayloadDecoder]] = {
    EventType.SOURCE_EMAIL_RAW_CAPTURED: {EVENT_SCHEMA_VERSION: RawCaptured.from_dict},
    EventType.SOURCE_EMAIL_METADATA_CHANGED: {
        EVENT_SCHEMA_VERSION: MetadataChanged.from_dict
    },
    EventType.SOURCE_EMAIL_MAILBOX_MEMBERSHIP_CHANGED: {
        EVENT_SCHEMA_VERSION: MailboxMembershipChanged.from_dict
    },
    EventType.SOURCE_EMAIL_DESTROYED: {EVENT_SCHEMA_VERSION: EmailDestroyed.from_dict},
    EventType.SOURCE_ACCOUNT_DISCONNECTED: {
        EVENT_SCHEMA_VERSION: AccountDisconnected.from_dict
    },
    EventType.CONTENT_READY: {EVENT_SCHEMA_VERSION: ContentReady.from_dict},
    EventType.CONTENT_PROCESSING_FAILED: {
        EVENT_SCHEMA_VERSION: ContentProcessingFailed.from_dict
    },
    EventType.CONTENT_RESOURCE_DELETED: {
        EVENT_SCHEMA_VERSION: ContentResourceDeleted.from_dict
    },
    EventType.INDEXING_COMPLETED: {EVENT_SCHEMA_VERSION: IndexingCompleted.from_dict},
}

SUPPORTED_EVENT_VERSIONS: dict[EventType, frozenset[int]] = {
    event_type: frozenset(versions)
    for event_type, versions in EVENT_PAYLOAD_DECODERS.items()
}


def _versions_for(event_type: EventType) -> frozenset[int]:
    versions = SUPPORTED_EVENT_VERSIONS.get(event_type)
    if versions is None:
        raise UnsupportedEventError(f"unsupported event_type {event_type.value!r}")
    return versions


def decode_payload(envelope: EventEnvelope) -> EventPayload:
    """Decode the typed payload for an already-validated envelope."""
    versions = EVENT_PAYLOAD_DECODERS.get(envelope.event_type)
    if versions is None:
        raise UnsupportedEventError(
            f"unsupported event_type {envelope.event_type.value!r}"
        )
    decoder = versions.get(envelope.schema_version)
    if decoder is None:
        raise UnsupportedEventError(
            f"unsupported schema_version {envelope.schema_version} "
            f"for {envelope.event_type.value}"
        )
    return decoder(envelope.payload)


def decode_event(data: Mapping[str, object]) -> DecodedEvent:
    """Validate and decode an event from its wire representation."""
    envelope = EventEnvelope.from_dict(data)
    return DecodedEvent(envelope=envelope, payload=decode_payload(envelope))


def encode_event(envelope: EventEnvelope) -> dict[str, object]:
    """Render an envelope to its JSON-ready wire representation."""
    return envelope.to_dict()


def build_event(
    event_type: EventType,
    *,
    environment_id: uuid.UUID,
    payload: EventPayload | Mapping[str, object],
    occurred_at: datetime | None = None,
    source_account_id: uuid.UUID | None = None,
    resource_id: uuid.UUID | None = None,
    schema_version: int = EVENT_SCHEMA_VERSION,
    event_id: uuid.UUID | None = None,
) -> EventEnvelope:
    """Construct a validated envelope from a typed payload or mapping."""
    _versions_for(event_type)
    if schema_version not in _versions_for(event_type):
        raise UnsupportedEventError(
            f"unsupported schema_version {schema_version} for {event_type.value}"
        )
    mapping = (
        dict(payload)
        if isinstance(payload, Mapping)
        else cast(EventPayload, payload).to_dict()
    )
    return EventEnvelope(
        event_id=event_id or uuid.uuid4(),
        event_type=event_type,
        schema_version=schema_version,
        environment_id=environment_id,
        occurred_at=occurred_at or datetime.now(UTC),
        source_account_id=source_account_id,
        resource_id=resource_id,
        payload=mapping,
    )


def _parse_event_type(value: object) -> EventType:
    if not isinstance(value, str):
        raise ContractError("event_type must be a string")
    try:
        return EventType(value)
    except ValueError as exc:
        raise UnsupportedEventError(f"unsupported event_type {value!r}") from exc


def _as_mapping(value: object, context: str) -> Mapping[str, object]:
    if not isinstance(value, Mapping):
        raise ContractError(f"{context} must be an object")
    return cast(Mapping[str, object], value)


def _require_str(data: Mapping[str, object], key: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value:
        raise ContractError(f"{key!r} must be a non-empty string")
    return value


def _require_int(data: Mapping[str, object], key: str) -> int:
    value = data.get(key)
    if isinstance(value, bool) or not isinstance(value, int):
        raise ContractError(f"{key!r} must be an integer")
    return value


def _require_bool(data: Mapping[str, object], key: str) -> bool:
    value = data.get(key)
    if not isinstance(value, bool):
        raise ContractError(f"{key!r} must be a boolean")
    return value


def _str_tuple(data: Mapping[str, object], key: str) -> tuple[str, ...]:
    value = data.get(key)
    if not isinstance(value, (list, tuple)):
        raise ContractError(f"{key!r} must be a list of strings")
    items: list[str] = []
    for item in value:
        if not isinstance(item, str):
            raise ContractError(f"{key!r} must be a list of strings")
        items.append(item)
    return tuple(items)


def _require_uuid(data: Mapping[str, object], key: str) -> uuid.UUID:
    if data.get(key) is None:
        raise ContractError(f"{key!r} must be a UUID")
    return _parse_uuid(data.get(key), key)


def _optional_uuid(data: Mapping[str, object], key: str) -> uuid.UUID | None:
    value = data.get(key)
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


def _require_datetime(data: Mapping[str, object], key: str) -> datetime:
    value = data.get(key)
    return _parse_datetime(value, key)


def _parse_datetime(value: object, key: str) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str) and value:
        normalized = value[:-1] + "+00:00" if value.endswith("Z") else value
        try:
            parsed = datetime.fromisoformat(normalized)
        except ValueError as exc:
            raise ContractError(f"{key!r} must be an ISO-8601 datetime") from exc
    else:
        raise ContractError(f"{key!r} must be an ISO-8601 datetime")
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _format_datetime(value: datetime) -> str:
    normalized = value if value.tzinfo is not None else value.replace(tzinfo=UTC)
    return normalized.astimezone(UTC).isoformat()


def _encode_optional_uuid(value: uuid.UUID | None) -> str | None:
    return None if value is None else str(value)
