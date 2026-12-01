"""Process one captured email into versioned, normalised content.

The service fences every write against the current source generation and
lifecycle. It persists the normalised body and extracted attachment text, the
run state and ``content.ready`` outbox events in one transaction.
"""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass

from rosalind_contracts import ContentReady, EventType

from rosalind_content_processing.application.ports.attachment_extractor import (
    AttachmentExtractor,
)
from rosalind_content_processing.application.ports.environments import (
    DataEnvironment,
)
from rosalind_content_processing.application.ports.extraction import (
    ContentUnitOfWork,
)
from rosalind_content_processing.application.ports.html import HtmlParser
from rosalind_content_processing.application.ports.mime_parser import MimeParser
from rosalind_content_processing.application.ports.raw_message import RawMessageReader
from rosalind_content_processing.domain.attachment import (
    AttachmentExtraction,
    AttachmentStatus,
)
from rosalind_content_processing.domain.mime import ParsedAttachment, ParsedMime
from rosalind_content_processing.domain.profile import ProcessingProfileSpec
from rosalind_content_processing.domain.text import select_clean_text

_PROCESSABLE_STATUSES = frozenset({"active", "trashed"})
_PARTIAL_ATTACHMENT_STATUSES = frozenset(
    {
        AttachmentStatus.FAILED,
        AttachmentStatus.REJECTED_LIMIT,
        AttachmentStatus.TOO_LARGE,
        AttachmentStatus.ENCRYPTED,
    }
)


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
        attachment_extractor: AttachmentExtractor,
        max_message_bytes: int,
        attachment_max_bytes: int,
        max_extracted_text_chars: int = 1_000_000,
    ) -> None:
        self._parser = parser
        self._html_parser = html_parser
        self._raw_reader = raw_reader
        self._attachment_extractor = attachment_extractor
        self._max_message_bytes = max_message_bytes
        self._attachment_max_bytes = attachment_max_bytes
        self._max_extracted_text_chars = max_extracted_text_chars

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
        normalised_text, body_truncated = _truncate(
            normalised_text, self._max_extracted_text_chars
        )
        raw_text = _truncate_optional(parsed.text_plain, self._max_extracted_text_chars)
        original_html = _truncate_optional(
            parsed.text_html, self._max_extracted_text_chars
        )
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
            raw_text=raw_text,
            normalised_text=normalised_text,
            original_html=original_html,
        )
        if body_truncated:
            uow.extractions.add_diagnostic(
                run_id=run.id,
                category="truncated_output",
                detail=(
                    "normalised body exceeded "
                    f"{self._max_extracted_text_chars} characters"
                ),
                terminal=False,
            )
        for warning in parsed.warnings:
            uow.extractions.add_diagnostic(
                run_id=run.id,
                category=warning.code,
                detail=warning.detail,
                terminal=False,
            )
        _enqueue_ready(
            uow,
            environment=environment,
            source_account_id=context.source_account_id,
            resource_id=resource_id,
            generation=expected_generation,
            profile=profile,
            content_kind="email_body",
            attachment_id=None,
            extracted_content_id=content_id,
            extracted_content_hash=extracted_hash,
        )

        run_status = self._process_attachments(
            uow,
            environment=environment,
            source_account_id=context.source_account_id,
            resource_id=resource_id,
            source_generation=expected_generation,
            profile_id=profile_id,
            profile=profile,
            run_id=run.id,
            parsed=parsed,
        )

        uow.extractions.complete_run(run.id, status=run_status)
        uow.commit()

        return ProcessOutcome(
            status="processed",
            extracted_content_id=content_id,
            extracted_content_hash=extracted_hash,
            warning_count=len(parsed.warnings),
            attachment_count=len(parsed.attachments),
        )

    def _process_attachments(
        self,
        uow: ContentUnitOfWork,
        *,
        environment: DataEnvironment,
        source_account_id: uuid.UUID,
        resource_id: uuid.UUID,
        source_generation: int,
        profile_id: uuid.UUID,
        profile: ProcessingProfileSpec,
        run_id: uuid.UUID,
        parsed: ParsedMime,
    ) -> str:
        run_status = "completed"
        for part in parsed.attachments:
            attachment_id = uow.extractions.upsert_attachment(
                resource_id=resource_id,
                source_generation=source_generation,
                part=part,
            )
            result = self._extract(part)
            uow.extractions.set_attachment_result(
                attachment_id,
                status=result.status.value,
                extractor_name=result.method,
                extractor_version=None,
                error=result.error,
                page_count=result.page_count,
                truncated=result.truncated,
            )
            if result.status is AttachmentStatus.DONE and result.text:
                attachment_hash = _sha256_text(result.text)
                content_id = uow.extractions.upsert_attachment_content(
                    run_id=run_id,
                    attachment_id=attachment_id,
                    resource_id=resource_id,
                    source_generation=source_generation,
                    processing_profile_id=profile_id,
                    original_content_hash=part.sha256,
                    extracted_content_hash=attachment_hash,
                    raw_text=result.text,
                    normalised_text=result.text,
                )
                _enqueue_ready(
                    uow,
                    environment=environment,
                    source_account_id=source_account_id,
                    resource_id=resource_id,
                    generation=source_generation,
                    profile=profile,
                    content_kind="attachment_text",
                    attachment_id=attachment_id,
                    extracted_content_id=content_id,
                    extracted_content_hash=attachment_hash,
                )
            else:
                uow.extractions.add_diagnostic(
                    run_id=run_id,
                    category=f"attachment_{result.status.value}",
                    detail=result.error,
                    terminal=False,
                )
            if result.status in _PARTIAL_ATTACHMENT_STATUSES:
                run_status = "partial"
        return run_status

    def _extract(self, part: ParsedAttachment) -> AttachmentExtraction:
        if part.size_bytes > self._attachment_max_bytes:
            return AttachmentExtraction(
                status=AttachmentStatus.REJECTED_LIMIT,
                error=f"size {part.size_bytes} exceeds {self._attachment_max_bytes}",
            )
        try:
            return self._attachment_extractor.extract(
                data=part.data,
                filename=part.filename,
                declared_mime=part.declared_mime,
                detected_mime=part.detected_mime,
            )
        except Exception as exc:  # noqa: BLE001 - never fail the email for one part
            return AttachmentExtraction(
                status=AttachmentStatus.FAILED,
                error=f"{type(exc).__name__}: {exc}",
            )


def _enqueue_ready(
    uow: ContentUnitOfWork,
    *,
    environment: DataEnvironment,
    source_account_id: uuid.UUID,
    resource_id: uuid.UUID,
    generation: int,
    profile: ProcessingProfileSpec,
    content_kind: str,
    attachment_id: uuid.UUID | None,
    extracted_content_id: uuid.UUID,
    extracted_content_hash: str,
) -> None:
    payload = ContentReady(
        source_generation=generation,
        content_kind=content_kind,
        attachment_id=attachment_id,
        extracted_content_id=extracted_content_id,
        extracted_content_hash=extracted_content_hash,
        profile_version=profile.fingerprint,
    ).to_dict()
    payload.update(
        {
            "environment_id": str(environment.id),
            "source_account_id": str(source_account_id),
            "resource_id": str(resource_id),
        }
    )
    uow.outbox.enqueue(
        event_type=EventType.CONTENT_READY.value,
        aggregate_type="email",
        aggregate_id=resource_id,
        aggregate_generation=generation,
        payload=payload,
    )


def _truncate(text: str, cap: int) -> tuple[str, bool]:
    if len(text) <= cap:
        return text, False
    cut = text.rfind("\n", 0, cap)
    if cut <= 0:
        cut = cap
    return text[:cut], True


def _truncate_optional(text: str | None, cap: int) -> str | None:
    if text is None:
        return None
    truncated, _ = _truncate(text, cap)
    return truncated


def _sha256_text(text: str) -> str:
    return _sha256_bytes(text.encode("utf-8"))


def _sha256_bytes(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()
