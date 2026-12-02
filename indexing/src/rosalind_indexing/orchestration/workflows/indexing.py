"""Indexing workflows.

Started by the content-processing outbox relay with the encoded event envelope.
The workflow only coordinates activities; it never touches the database, object
storage or a model runtime directly.
"""

from __future__ import annotations

from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy

from rosalind_indexing.orchestration.contracts import (
    DeleteIndexedResourceInput,
    DeleteIndexedResourceOutcome,
    DispatchOutboxInput,
    IndexContentInput,
    IndexContentOutcome,
)

with workflow.unsafe.imports_passed_through():
    from rosalind_contracts import (
        ContentReady,
        ContentResourceDeleted,
        EventType,
        decode_event,
    )

    from rosalind_indexing.orchestration.activities.indexing import (
        delete_indexed_resource,
        dispatch_indexing_outbox,
        index_content,
    )

_RETRY = RetryPolicy(
    maximum_attempts=3,
    initial_interval=timedelta(seconds=5),
    backoff_coefficient=2.0,
)


@workflow.defn
class IndexContentWorkflow:
    @workflow.run
    async def run(self, event: dict[str, object]) -> IndexContentOutcome:
        decoded = decode_event(event)
        if decoded.envelope.event_type is not EventType.CONTENT_READY:
            raise ValueError(f"unexpected event {decoded.envelope.event_type}")
        payload = decoded.payload
        if not isinstance(payload, ContentReady):
            raise ValueError("unexpected payload for content.ready")
        resource_id = decoded.envelope.resource_id
        if resource_id is None:
            raise ValueError("content.ready event is missing resource_id")

        outcome = await workflow.execute_activity(
            index_content,
            IndexContentInput(
                environment_id=decoded.envelope.environment_id,
                resource_id=resource_id,
                content_id=payload.extracted_content_id,
                source_generation=payload.source_generation,
                content_hash=payload.extracted_content_hash,
                content_kind=payload.content_kind,
                attachment_id=payload.attachment_id,
            ),
            start_to_close_timeout=timedelta(minutes=30),
            retry_policy=_RETRY,
        )
        await workflow.execute_activity(
            dispatch_indexing_outbox,
            DispatchOutboxInput(environment_id=decoded.envelope.environment_id),
            start_to_close_timeout=timedelta(minutes=5),
            retry_policy=_RETRY,
        )
        return outcome


@workflow.defn
class DeleteIndexedResourceWorkflow:
    @workflow.run
    async def run(self, event: dict[str, object]) -> DeleteIndexedResourceOutcome:
        decoded = decode_event(event)
        if decoded.envelope.event_type is not EventType.CONTENT_RESOURCE_DELETED:
            raise ValueError(f"unexpected event {decoded.envelope.event_type}")
        payload = decoded.payload
        if not isinstance(payload, ContentResourceDeleted):
            raise ValueError("unexpected payload for content.resource.deleted")
        resource_id = decoded.envelope.resource_id
        if resource_id is None:
            raise ValueError("deleted event is missing resource_id")

        return await workflow.execute_activity(
            delete_indexed_resource,
            DeleteIndexedResourceInput(
                environment_id=decoded.envelope.environment_id,
                resource_id=resource_id,
                source_generation=payload.source_generation,
                reason=payload.purge_status,
            ),
            start_to_close_timeout=timedelta(minutes=10),
            retry_policy=_RETRY,
        )
