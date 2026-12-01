"""Capture a raw RFC 5322 message snapshot into the user's object storage.

The connector streams opaque bytes; this service computes the SHA-256, enforces
the size cap, writes a deterministic per-generation object, marks the email as
captured and enqueues ``source.email.raw_captured`` through the outbox. The
content is never parsed here.

Generation fencing: callers pass the generation they intend to capture. If the
email has moved on or is no longer active, nothing is written.
"""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass
from enum import StrEnum

from rosalind_contracts import EventType, RawCaptured

from rosalind_source_integration.application.ports.connector import (
    RawMessageDownloader,
)
from rosalind_source_integration.application.ports.environments import (
    DataEnvironment,
)
from rosalind_source_integration.application.ports.object_storage import ObjectStorage
from rosalind_source_integration.application.ports.unit_of_work import (
    EmailCaptureView,
    UnitOfWork,
)


class RawMessageTooLarge(RuntimeError):
    """The raw message exceeds the configured maximum size."""


class CaptureStatus(StrEnum):
    CAPTURED = "captured"
    ALREADY_CAPTURED = "already_captured"
    SKIPPED = "skipped"
    STALE = "stale"


@dataclass(frozen=True, slots=True)
class CaptureOutcome:
    status: CaptureStatus
    raw_object_key: str | None = None
    raw_sha256: str | None = None
    size_bytes: int | None = None


@dataclass(frozen=True, slots=True)
class CaptureBatchOutcome:
    captured: int = 0
    already_captured: int = 0
    skipped: int = 0
    stale: int = 0
    failed: int = 0


def raw_object_key(environment: DataEnvironment, record: EmailCaptureView) -> str:
    prefix = environment.object_prefix.rstrip("/")
    return (
        f"{prefix}/raw/{record.source_account_id}/{record.source_email_id}/"
        f"{record.source_generation}.eml"
    )


class RawMessageCapture:
    def __init__(self, storage: ObjectStorage, *, max_message_bytes: int) -> None:
        self._storage = storage
        self._max_message_bytes = max_message_bytes

    async def capture(
        self,
        *,
        environment: DataEnvironment,
        connector: RawMessageDownloader,
        uow: UnitOfWork,
        email_id: uuid.UUID,
        expected_generation: int,
    ) -> CaptureOutcome:
        record = uow.emails.get_capture_view(email_id)
        if record is None:
            return CaptureOutcome(status=CaptureStatus.SKIPPED)
        if record.source_generation != expected_generation:
            return CaptureOutcome(status=CaptureStatus.STALE)
        if record.source_status != "active":
            return CaptureOutcome(status=CaptureStatus.SKIPPED)
        if (
            record.raw_capture_status == "captured"
            and record.raw_object_key is not None
            and record.raw_sha256 is not None
        ):
            return CaptureOutcome(
                status=CaptureStatus.ALREADY_CAPTURED,
                raw_object_key=record.raw_object_key,
                raw_sha256=record.raw_sha256,
            )
        if record.source_blob_id is None:
            return CaptureOutcome(status=CaptureStatus.SKIPPED)

        digest = hashlib.sha256()
        buffer = bytearray()
        async for chunk in connector.download_raw_message(
            source_email_id=record.source_email_id,
            blob_id=record.source_blob_id,
        ):
            digest.update(chunk)
            buffer.extend(chunk)
            if len(buffer) > self._max_message_bytes:
                raise RawMessageTooLarge(
                    f"raw message for {email_id} exceeds "
                    f"{self._max_message_bytes} bytes"
                )

        content_hash = f"sha256:{digest.hexdigest()}"
        object_key = raw_object_key(environment, record)
        self._storage.put(object_key, bytes(buffer))

        uow.emails.mark_raw_captured(
            email_id, raw_object_key=object_key, raw_sha256=content_hash
        )
        payload = RawCaptured(
            source_object_id=record.source_email_id,
            source_generation=record.source_generation,
            raw_object_key=object_key,
            source_content_hash=content_hash,
            raw_size_bytes=len(buffer),
        ).to_dict()
        payload.update(
            {
                "environment_id": str(environment.id),
                "source_account_id": str(record.source_account_id),
                "resource_id": str(record.id),
            }
        )
        uow.outbox.enqueue(
            event_type=EventType.SOURCE_EMAIL_RAW_CAPTURED.value,
            aggregate_type="email",
            aggregate_id=record.id,
            aggregate_generation=record.source_generation,
            payload=payload,
        )
        uow.commit()

        return CaptureOutcome(
            status=CaptureStatus.CAPTURED,
            raw_object_key=object_key,
            raw_sha256=content_hash,
            size_bytes=len(buffer),
        )

    async def capture_pending(
        self,
        *,
        environment: DataEnvironment,
        connector: RawMessageDownloader,
        uow: UnitOfWork,
        account_id: uuid.UUID,
        limit: int = 50,
    ) -> CaptureBatchOutcome:
        counters = {
            "captured": 0,
            "already_captured": 0,
            "skipped": 0,
            "stale": 0,
            "failed": 0,
        }
        for view in uow.emails.list_pending_capture(account_id, limit):
            try:
                outcome = await self.capture(
                    environment=environment,
                    connector=connector,
                    uow=uow,
                    email_id=view.id,
                    expected_generation=view.source_generation,
                )
            except RawMessageTooLarge as exc:
                uow.emails.mark_capture_failed(view.id, str(exc))
                uow.commit()
                counters["failed"] += 1
                continue
            counters[outcome.status.value] += 1
        return CaptureBatchOutcome(**counters)
