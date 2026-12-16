"""Indexing workflows.

Started by the content-processing outbox relay with the encoded event envelope.
The workflow only coordinates activities; it never touches the database, object
storage or a model runtime directly.
"""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

from temporalio import workflow
from temporalio.common import RetryPolicy

from rosalind_indexing.orchestration.contracts import (
    ActivateProfilesInput,
    ActivateProfilesOutcome,
    DeleteIndexedResourceInput,
    DeleteIndexedResourceOutcome,
    DispatchOutboxInput,
    IndexContentInput,
    IndexContentOutcome,
    ListReindexCandidatesInput,
    ReconcileInput,
    ReconcileOutcome,
    ReindexOutcome,
    ReprocessOutcome,
)

with workflow.unsafe.imports_passed_through():
    from rosalind_contracts import (
        ContentReady,
        ContentResourceDeleted,
        EventType,
        decode_event,
    )

    from rosalind_indexing.orchestration.activities.indexing import (
        activate_profiles,
        delete_indexed_resource,
        dispatch_indexing_outbox,
        index_content,
        list_reindex_candidates,
        reconcile_environment,
        reindex_content,
    )

_RETRY = RetryPolicy(
    maximum_attempts=3,
    initial_interval=timedelta(seconds=5),
    backoff_coefficient=2.0,
)


@workflow.defn
class IndexContentWorkflow:
    @workflow.run
    async def run(self, event: dict[str, Any]) -> IndexContentOutcome:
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
    async def run(self, event: dict[str, Any]) -> DeleteIndexedResourceOutcome:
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


@workflow.defn
class ReindexWorkflow:
    """Backfill the configured profiles over existing extracted content."""

    @workflow.run
    async def run(self, request: dict[str, Any]) -> ReindexOutcome:
        environment_id = _require_uuid(request, "environment_id")
        batch_size = _int(request, "batch_size", 50)
        after = _optional_uuid(request, "after")
        processed = _int(request, "processed", 0)
        indexed = _int(request, "indexed", 0)
        skipped = _int(request, "skipped", 0)

        while True:
            batch = await workflow.execute_activity(
                list_reindex_candidates,
                ListReindexCandidatesInput(
                    environment_id=environment_id,
                    after=after,
                    limit=batch_size,
                ),
                start_to_close_timeout=timedelta(minutes=5),
                retry_policy=_RETRY,
            )
            if not batch.items:
                break
            for item in batch.items:
                outcome = await workflow.execute_activity(
                    reindex_content,
                    IndexContentInput(
                        environment_id=environment_id,
                        resource_id=item.resource_id,
                        content_id=item.content_id,
                        source_generation=item.source_generation,
                        content_hash=item.content_hash,
                        content_kind=item.content_kind,
                        attachment_id=item.attachment_id,
                    ),
                    start_to_close_timeout=timedelta(minutes=30),
                    retry_policy=_RETRY,
                )
                processed += 1
                if outcome.status == "indexed":
                    indexed += 1
                else:
                    skipped += 1
            after = batch.next_cursor
            if after is None:
                break
            if workflow.info().is_continue_as_new_suggested():
                workflow.continue_as_new(
                    {
                        "environment_id": str(environment_id),
                        "after": str(after),
                        "batch_size": batch_size,
                        "processed": processed,
                        "indexed": indexed,
                        "skipped": skipped,
                    }
                )
        return ReindexOutcome(processed=processed, indexed=indexed, skipped=skipped)


@workflow.defn
class ReprocessEnvironmentWorkflow:
    """Build new index output, then optionally activate it (blue-green).

    Started explicitly by an authorized operator/API request, never by a code
    deployment. Reindexes from persisted extracted content in bounded batches,
    then activates the configured profiles only after reindexing completes.
    """

    @workflow.run
    async def run(self, request: dict[str, Any]) -> ReprocessOutcome:
        environment_id = _require_uuid(request, "environment_id")
        migration_id = _require_uuid(request, "migration_id")
        batch_size = _int(request, "batch_size", 50)
        activate = bool(request.get("activate", True))

        reindex_request: dict[str, object] = {
            "environment_id": str(environment_id),
            "batch_size": batch_size,
        }
        reindexed = await workflow.execute_child_workflow(
            ReindexWorkflow.run,
            reindex_request,
            id=f"reprocess-reindex:{environment_id}:{migration_id}",
        )

        chunking_profile_id: uuid.UUID | None = None
        embedding_profile_id: uuid.UUID | None = None
        if activate:
            activate_request: dict[str, object] = {
                "environment_id": str(environment_id)
            }
            activated = await workflow.execute_child_workflow(
                ActivateProfilesWorkflow.run,
                activate_request,
                id=f"reprocess-activate:{environment_id}:{migration_id}",
            )
            chunking_profile_id = activated.chunking_profile_id
            embedding_profile_id = activated.embedding_profile_id

        return ReprocessOutcome(
            processed=reindexed.processed,
            indexed=reindexed.indexed,
            skipped=reindexed.skipped,
            activated=activate,
            chunking_profile_id=chunking_profile_id,
            embedding_profile_id=embedding_profile_id,
        )


@workflow.defn
class ActivateProfilesWorkflow:
    @workflow.run
    async def run(self, request: dict[str, Any]) -> ActivateProfilesOutcome:
        environment_id = _require_uuid(request, "environment_id")
        return await workflow.execute_activity(
            activate_profiles,
            ActivateProfilesInput(environment_id=environment_id),
            start_to_close_timeout=timedelta(minutes=5),
            retry_policy=_RETRY,
        )


@workflow.defn
class ReconcileIndexingWorkflow:
    @workflow.run
    async def run(self, request: dict[str, Any]) -> ReconcileOutcome:
        environment_id = _require_uuid(request, "environment_id")
        return await workflow.execute_activity(
            reconcile_environment,
            ReconcileInput(environment_id=environment_id),
            start_to_close_timeout=timedelta(minutes=30),
            retry_policy=_RETRY,
        )


def _require_uuid(request: dict[str, object], key: str) -> uuid.UUID:
    value = request.get(key)
    if value is None:
        raise ValueError(f"missing {key}")
    return uuid.UUID(str(value))


def _optional_uuid(request: dict[str, object], key: str) -> uuid.UUID | None:
    value = request.get(key)
    if value is None:
        return None
    return uuid.UUID(str(value))


def _int(request: dict[str, object], key: str, default: int) -> int:
    value = request.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{key} must be an integer")
    return value
