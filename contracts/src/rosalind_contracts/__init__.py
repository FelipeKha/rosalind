"""Rosalind shared contracts: versioned events and read-only schema views.

Pure standard library only. Consumers (source-integration, content-processing,
database-management) import this package so there is a single source of truth
for the event wire format and the cross-service column contracts.
"""

from __future__ import annotations

from rosalind_contracts.events import (
    EVENT_PAYLOAD_DECODERS,
    SUPPORTED_EVENT_VERSIONS,
    AccountDisconnected,
    ContentProcessingFailed,
    ContentReady,
    ContentResourceDeleted,
    ContractError,
    DecodedEvent,
    EmailDestroyed,
    EventEnvelope,
    EventPayload,
    EventType,
    MailboxMembershipChanged,
    MetadataChanged,
    RawCaptured,
    UnsupportedEventError,
    build_event,
    decode_event,
    decode_payload,
    encode_event,
)
from rosalind_contracts.schema import (
    CAPTURED_STATUS,
    ENVIRONMENT_COLUMNS,
    PROCESSABLE_SOURCE_STATUSES,
    SOURCE_EMAILS_READ_COLUMNS,
    SOURCE_EMAILS_TABLE,
    SOURCE_SCHEMA,
    EnvironmentRef,
    SourceEmailRef,
    missing_environment_columns,
    missing_source_email_columns,
    verify_environment_columns,
    verify_source_email_columns,
)
from rosalind_contracts.versions import CONTRACT_VERSION, EVENT_SCHEMA_VERSION

__all__ = [
    "CAPTURED_STATUS",
    "CONTRACT_VERSION",
    "ENVIRONMENT_COLUMNS",
    "EVENT_PAYLOAD_DECODERS",
    "EVENT_SCHEMA_VERSION",
    "PROCESSABLE_SOURCE_STATUSES",
    "SOURCE_EMAILS_READ_COLUMNS",
    "SOURCE_EMAILS_TABLE",
    "SOURCE_SCHEMA",
    "SUPPORTED_EVENT_VERSIONS",
    "AccountDisconnected",
    "ContentProcessingFailed",
    "ContentReady",
    "ContentResourceDeleted",
    "ContractError",
    "DecodedEvent",
    "EmailDestroyed",
    "EnvironmentRef",
    "EventEnvelope",
    "EventPayload",
    "EventType",
    "MailboxMembershipChanged",
    "MetadataChanged",
    "RawCaptured",
    "SourceEmailRef",
    "UnsupportedEventError",
    "build_event",
    "decode_event",
    "decode_payload",
    "encode_event",
    "missing_environment_columns",
    "missing_source_email_columns",
    "verify_environment_columns",
    "verify_source_email_columns",
]
