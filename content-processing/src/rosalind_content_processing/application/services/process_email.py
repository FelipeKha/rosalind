"""Process one captured email into a versioned, normalised body.

The service fences every write against the current source generation and
lifecycle. It persists the extracted body, run state and a ``content.ready``
outbox event in one transaction. Attachments are handled by a later stage.
"""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass

from rosalind_contracts import ContentReady, EventType

from rosalind_content_processing.application.ports.environments import (
    DataEnvironment,
)
from rosalind_content_processing.application.ports.extraction import (
    ContentUnitOfWork,
)
from rosalind_content_processing.application.ports.html import HtmlParser
from rosalind_content_processing.application.ports.mime_parser import MimeParser
from rosalind_content_processing.application.ports.raw_message import RawMessageReader
from rosalind_content_processing.domain.profile import ProcessingProfileSpec
from rosalind_content_processing.domain.text import select_clean_text

_PROCESSABLE_STATUSES = frozenset({"active", "trashed"})


class RawMessageTooLarge(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class ProcessOutcome:
    status: str  # processed | already_processed | stale | skipped
    extracted_content_id: uuid.UUID | None = None
    extracted_content_hash: str | None = None
    warning_count: int = 0
    attachment_count: int = 0


class ProcessEmailService:
    def __init__(
        self,
        *,
        parser: MimeParser,
        html_parser: HtmlParser,
        raw_reader: RawMessageReader,
        max_message_bytes: int,
    ) -> None:
        self._parser = parser
        self._html_parser = html_parser
        self._raw_reader = raw_reader
        self._max_message_bytes = max_message_bytes

    def process(
        self,
        *,
        uow: ContentUnitOfWork,
        environment: DataEnvironment,
        resource_id: uuid.UUID,
        expected_generation: int,
        expected_content_hash: str | None,
        profile: ProcessingProfileSpec,
    ) -> ProcessOutcome:
        context = uow.email_context.get(resource_id)
        if context is None:
            return ProcessOutcome(status="skipped")
        if context.source_generation != expected_generation:
            return ProcessOutcome(status="stale")
        if context.source_status not in _PROCESSABLE_STATUSES:
            return ProcessOutcome(status="skipped")
        if context.raw_capture_status != "captured" or context.raw_object_key is None:
            return ProcessOutcome(status="skipped")
        if (
            expected_content_hash is not None
            and context.raw_sha256 is not None
            and context.raw_sha256 != expected_content_hash
        ):
            return ProcessOutcome(status="stale")

        profile_id = uow.profiles.get_or_create(profile)
        run = uow.extractions.get_or_create_run(
            resource_id=resource_id,
            source_account_id=context.source_account_id,
            source_generation=expected_generation,
            processing_profile_id=profile_id,
        )
        if run.status == "completed":
            return ProcessOutcome(status="already_processed")

        raw = self._raw_reader.get(context.raw_object_key)
        if len(raw) > self._max_message_bytes:
            raise RawMessageTooLarge(
                f"raw message for {resource_id} exceeds {self._max_message_bytes}"
            )

        parsed = self._parser.parse(raw)
        html_doc = (
            self._html_parser.parse(parsed.text_html) if parsed.text_html else None
        )
        normalised_text, _method = select_clean_text(parsed.text_plain, html_doc)
        extracted_hash = _sha256_text(normalised_text)
        original_hash = context.raw_sha256 or _sha256_bytes(raw)

        latest = uow.email_context.get(resource_id)
        if (
            latest is None
            or latest.source_generation != expected_generation
            or latest.source_status not in _PROCESSABLE_STATUSES
        ):
            uow.extractions.complete_run(run.id, status="stale")
            uow.commit()
            return ProcessOutcome(status="stale")

        content_id = uow.extractions.upsert_body(
            run_id=run.id,
            resource_id=resource_id,
            source_generation=expected_generation,
            processing_profile_id=profile_id,
            original_content_hash=original_hash,
            extracted_content_hash=extracted_hash,
            raw_text=parsed.text_plain,
            normalised_text=normalised_text,
            original_html=parsed.text_html,
        )
        for warning in parsed.warnings:
            uow.extractions.add_diagnostic(
                run_id=run.id,
                category=warning.code,
                detail=warning.detail,
                terminal=False,
            )

        uow.extractions.complete_run(run.id, status="completed")
        payload = ContentReady(
            source_generation=expected_generation,
            content_kind="email_body",
            attachment_id=None,
            extracted_content_id=content_id,
            extracted_content_hash=extracted_hash,
            profile_version=profile.fingerprint,
        ).to_dict()
        payload.update(
            {
                "environment_id": str(environment.id),
                "source_account_id": str(context.source_account_id),
                "resource_id": str(resource_id),
            }
        )
        uow.outbox.enqueue(
            event_type=EventType.CONTENT_READY.value,
            aggregate_type="email",
            aggregate_id=resource_id,
            aggregate_generation=expected_generation,
            payload=payload,
        )
        uow.commit()

        return ProcessOutcome(
            status="processed",
            extracted_content_id=content_id,
            extracted_content_hash=extracted_hash,
            warning_count=len(parsed.warnings),
            attachment_count=len(parsed.attachments),
        )


def _sha256_text(text: str) -> str:
    return _sha256_bytes(text.encode("utf-8"))


def _sha256_bytes(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()
