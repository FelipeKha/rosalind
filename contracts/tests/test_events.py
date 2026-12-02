from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest

from rosalind_contracts import (
    AccountDisconnected,
    ContentProcessingFailed,
    ContentReady,
    ContentResourceDeleted,
    ContractError,
    EmailDestroyed,
    EventType,
    IndexingCompleted,
    MailboxMembershipChanged,
    MetadataChanged,
    RawCaptured,
    UnsupportedEventError,
    build_event,
    decode_event,
    decode_payload,
    encode_event,
)
from rosalind_contracts.versions import EVENT_SCHEMA_VERSION

ENV = uuid.UUID("11111111-1111-1111-1111-111111111111")
ACCOUNT = uuid.UUID("22222222-2222-2222-2222-222222222222")
RESOURCE = uuid.UUID("33333333-3333-3333-3333-333333333333")
WHEN = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)


def _roundtrip(event_type: EventType, payload: object) -> None:
    envelope = build_event(
        event_type,
        environment_id=ENV,
        source_account_id=ACCOUNT,
        resource_id=RESOURCE,
        occurred_at=WHEN,
        payload=payload,  # type: ignore[arg-type]
    )
    wire = encode_event(envelope)
    assert wire["event_type"] == event_type.value
    assert wire["schema_version"] == EVENT_SCHEMA_VERSION
    assert wire["environment_id"] == str(ENV)
    assert wire["occurred_at"] == "2026-12-01T10:00:00+00:00"

    decoded = decode_event(wire)
    assert decoded.envelope.environment_id == ENV
    assert decoded.envelope.source_account_id == ACCOUNT
    assert decoded.envelope.resource_id == RESOURCE
    assert decoded.payload == payload


def test_roundtrip_all_events() -> None:
    attachment = uuid.UUID("44444444-4444-4444-4444-444444444444")
    content = uuid.UUID("55555555-5555-5555-5555-555555555555")

    _roundtrip(
        EventType.SOURCE_EMAIL_RAW_CAPTURED,
        RawCaptured(
            source_object_id="e1",
            source_generation=3,
            raw_object_key="env/raw/e1.eml",
            source_content_hash="sha256:abc",
            raw_size_bytes=1024,
        ),
    )
    _roundtrip(
        EventType.SOURCE_EMAIL_METADATA_CHANGED,
        MetadataChanged(changed_fields=("keywords", "mailboxes")),
    )
    _roundtrip(
        EventType.SOURCE_EMAIL_MAILBOX_MEMBERSHIP_CHANGED,
        MailboxMembershipChanged(changed_mailbox_count=2),
    )
    _roundtrip(
        EventType.SOURCE_EMAIL_DESTROYED,
        EmailDestroyed(source_object_id="e1", source_generation=4, reason="destroyed"),
    )
    _roundtrip(
        EventType.SOURCE_ACCOUNT_DISCONNECTED,
        AccountDisconnected(reason="credential_revoked"),
    )
    _roundtrip(
        EventType.CONTENT_READY,
        ContentReady(
            source_generation=3,
            content_kind="email_body",
            attachment_id=None,
            extracted_content_id=content,
            extracted_content_hash="sha256:def",
            profile_version="profile/1",
        ),
    )
    _roundtrip(
        EventType.CONTENT_READY,
        ContentReady(
            source_generation=3,
            content_kind="attachment_text",
            attachment_id=attachment,
            extracted_content_id=content,
            extracted_content_hash="sha256:def",
            profile_version="profile/1",
        ),
    )
    _roundtrip(
        EventType.CONTENT_PROCESSING_FAILED,
        ContentProcessingFailed(
            source_generation=3,
            status="failed",
            error_category="mime_parse",
            attempt_count=5,
            terminal=True,
        ),
    )
    _roundtrip(
        EventType.CONTENT_RESOURCE_DELETED,
        ContentResourceDeleted(source_generation=4, purge_status="completed"),
    )
    _roundtrip(
        EventType.INDEXING_COMPLETED,
        IndexingCompleted(
            source_generation=3,
            content_kind="email_body",
            attachment_id=None,
            extracted_content_id=content,
            chunking_profile_id=uuid.UUID("66666666-6666-6666-6666-666666666666"),
            embedding_profile_id=uuid.UUID("77777777-7777-7777-7777-777777777777"),
            chunk_count=4,
        ),
    )


def test_unknown_event_type_rejected() -> None:
    with pytest.raises(UnsupportedEventError):
        decode_event(
            {
                "event_id": str(uuid.uuid4()),
                "event_type": "source.email.made_up",
                "schema_version": 1,
                "environment_id": str(ENV),
                "occurred_at": "2026-12-01T10:00:00Z",
                "payload": {},
            }
        )


def test_unknown_schema_version_rejected() -> None:
    with pytest.raises(UnsupportedEventError):
        decode_event(
            {
                "event_id": str(uuid.uuid4()),
                "event_type": EventType.SOURCE_EMAIL_RAW_CAPTURED.value,
                "schema_version": 999,
                "environment_id": str(ENV),
                "occurred_at": "2026-12-01T10:00:00Z",
                "payload": {},
            }
        )


def test_accepts_zulu_timestamp() -> None:
    envelope = build_event(
        EventType.SOURCE_ACCOUNT_DISCONNECTED,
        environment_id=ENV,
        occurred_at=WHEN,
        payload=AccountDisconnected(reason="r"),
    )
    wire = envelope.to_dict()
    wire["occurred_at"] = "2026-12-01T10:00:00Z"
    decoded = decode_event(wire)
    assert decoded.envelope.occurred_at == WHEN


def test_bool_is_not_an_integer() -> None:
    with pytest.raises(ContractError):
        RawCaptured.from_dict(
            {
                "source_object_id": "e1",
                "source_generation": True,
                "raw_object_key": "k",
                "source_content_hash": "sha256:abc",
                "raw_size_bytes": 1,
            }
        )


def test_decode_payload_uses_envelope() -> None:
    envelope = build_event(
        EventType.SOURCE_EMAIL_METADATA_CHANGED,
        environment_id=ENV,
        payload=MetadataChanged(changed_fields=("subject",)),
    )
    assert decode_payload(envelope) == MetadataChanged(changed_fields=("subject",))
