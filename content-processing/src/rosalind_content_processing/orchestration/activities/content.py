"""Content-processing activities (all external I/O lives here)."""

from __future__ import annotations

import logging
import uuid
from collections.abc import Mapping

from rosalind_contracts import EventType
from temporalio import activity

from rosalind_content_processing.adapters.outbound.environments import (
    build_environment_resolver,
)
from rosalind_content_processing.adapters.outbound.extraction.html import (
    SelectolaxHtmlParser,
)
from rosalind_content_processing.adapters.outbound.extraction.mime import (
    PARSER_VERSION,
    StdlibMimeParser,
)
from rosalind_content_processing.adapters.outbound.extraction.subprocess_extractor import (  # noqa: E501
    SubprocessAttachmentExtractor,
)
from rosalind_content_processing.adapters.outbound.object_storage import (
    S3RawMessageReader,
)
from rosalind_content_processing.adapters.outbound.persistence import (
    ContentUnitOfWork,
    create_session_factory,
)
from rosalind_content_processing.adapters.outbound.temporal_publisher import (
    TemporalEventPublisher,
    get_temporal_client,
)
from rosalind_content_processing.application.ports.environments import (
    DataEnvironment,
)
from rosalind_content_processing.application.services.outbox_relay import OutboxRelay
from rosalind_content_processing.application.services.process_email import (
    ProcessEmailService,
)
from rosalind_content_processing.application.services.purge_content import (
    PurgeContentService,
)
from rosalind_content_processing.config import settings
from rosalind_content_processing.domain.profile import (
    ProcessingProfileSpec,
    build_profile_spec,
)
from rosalind_content_processing.domain.text import TEXTPREP_VERSION
from rosalind_content_processing.orchestration.contracts import (
    DispatchOutboxInput,
    ProcessActivityOutcome,
    ProcessEmailInput,
    PurgeEmailInput,
)
from rosalind_content_processing.orchestration.retry import (
    classify_activity_errors,
)

logger = logging.getLogger("rosalind.content_processing.processor")

_HTML_VERSION = SelectolaxHtmlParser.version
_ATTACHMENT_VERSIONS = {
    "pdf": "pymupdf",
    "docx": "python-docx",
    "xlsx": "openpyxl",
    "html": "selectolax",
    "text": "builtin",
}


def _resolve(environment_id: uuid.UUID) -> DataEnvironment:
    return build_environment_resolver().resolve(environment_id)


def _profile() -> ProcessingProfileSpec:
    return build_profile_spec(
        parser_name="stdlib-email",
        parser_version=PARSER_VERSION,
        html_normaliser_version=_HTML_VERSION,
        body_selection_version=TEXTPREP_VERSION,
        attachment_extractor_versions=_ATTACHMENT_VERSIONS,
        limits={
            "max_message_bytes": settings.max_message_bytes,
            "max_extracted_text_chars": settings.max_extracted_text_chars,
            "attachment_max_bytes": settings.attachment_max_bytes,
            "attachment_timeout_seconds": settings.attachment_timeout_seconds,
        },
    )


def _reader() -> S3RawMessageReader:
    return S3RawMessageReader(
        bucket=settings.s3_bucket,
        endpoint_url=settings.s3_endpoint,
        access_key=settings.s3_access_key,
        secret_key=settings.s3_secret_key,
        region=settings.s3_region,
    )


def _extractor() -> SubprocessAttachmentExtractor:
    return SubprocessAttachmentExtractor(
        max_output_chars=settings.max_extracted_text_chars,
        timeout_seconds=settings.attachment_timeout_seconds,
        max_bytes=settings.attachment_max_bytes,
    )


def _service() -> ProcessEmailService:
    return ProcessEmailService(
        parser=StdlibMimeParser(),
        html_parser=SelectolaxHtmlParser(),
        raw_reader=_reader(),
        attachment_extractor=_extractor(),
        max_message_bytes=settings.max_message_bytes,
        attachment_max_bytes=settings.attachment_max_bytes,
        max_extracted_text_chars=settings.max_extracted_text_chars,
    )


@activity.defn
@classify_activity_errors
def process_email_content(request: ProcessEmailInput) -> ProcessActivityOutcome:
    environment = _resolve(request.environment_id)
    factory = create_session_factory(environment.database_url)
    with ContentUnitOfWork(factory) as unit:
        outcome = _service().process(
            uow=unit,
            environment=environment,
            resource_id=request.resource_id,
            expected_generation=request.source_generation,
            expected_content_hash=request.source_content_hash,
            profile=_profile(),
        )
    logger.info(
        "email_processed",
        extra={
            "resource_id": str(request.resource_id),
            "source_generation": request.source_generation,
            "status": outcome.status,
            "attachments": outcome.attachment_count,
            "warnings": outcome.warning_count,
        },
    )
    return ProcessActivityOutcome(
        status=outcome.status,
        extracted_content_hash=outcome.extracted_content_hash,
        attachment_count=outcome.attachment_count,
    )


@activity.defn
@classify_activity_errors
def purge_email_content(request: PurgeEmailInput) -> None:
    environment = _resolve(request.environment_id)
    factory = create_session_factory(environment.database_url)
    with ContentUnitOfWork(factory) as unit:
        PurgeContentService().purge(
            uow=unit,
            environment=environment,
            resource_id=request.resource_id,
            source_generation=request.source_generation,
            reason=request.reason,
        )


def _index_workflow_id(event: Mapping[str, object], workflow_type: str) -> str:
    """Derive a content-generation-stable id for idempotent dispatch."""
    payload = event.get("payload")
    payload = payload if isinstance(payload, dict) else {}
    generation = payload.get("source_generation")
    source_account_id = event.get("source_account_id")
    resource_id = event.get("resource_id")
    content_id = payload.get("extracted_content_id")
    return f"index-content:{source_account_id}:{resource_id}:{generation}:{content_id}"


@activity.defn
@classify_activity_errors
async def dispatch_content_outbox(request: DispatchOutboxInput) -> int:
    environment = _resolve(request.environment_id)
    factory = create_session_factory(environment.database_url)
    client = await get_temporal_client()
    publisher = TemporalEventPublisher(
        client,
        id_prefix=f"indexing:{environment.id}",
        task_queue=settings.indexing_task_queue,
        workflow_types={
            EventType.CONTENT_READY.value: settings.content_ready_workflow_type,
            EventType.CONTENT_RESOURCE_DELETED.value: (
                settings.delete_indexed_resource_workflow_type
            ),
        },
        workflow_id_builder=_index_workflow_id,
    )
    relay = OutboxRelay(
        publisher,
        max_attempts=settings.outbox_max_attempts,
        retry_base_seconds=settings.outbox_retry_base_seconds,
        retry_max_seconds=settings.outbox_retry_max_seconds,
        lease_seconds=settings.outbox_lease_seconds,
    )
    with ContentUnitOfWork(factory) as unit:
        return await relay.relay(unit, limit=settings.outbox_batch_limit)
