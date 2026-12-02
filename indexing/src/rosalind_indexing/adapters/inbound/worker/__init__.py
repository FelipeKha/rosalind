"""Indexing Temporal worker bootstrap."""

from __future__ import annotations

import asyncio
import logging

from temporalio.client import Client
from temporalio.worker import Worker

from rosalind_indexing.config import settings
from rosalind_indexing.logging import configure_logging
from rosalind_indexing.orchestration.activities import (
    activate_profiles,
    delete_indexed_resource,
    dispatch_indexing_outbox,
    index_content,
    list_reindex_candidates,
    reconcile_environment,
    reindex_content,
)
from rosalind_indexing.orchestration.workflows import (
    ActivateProfilesWorkflow,
    DeleteIndexedResourceWorkflow,
    IndexContentWorkflow,
    ReconcileIndexingWorkflow,
    ReindexWorkflow,
)

logger = logging.getLogger("rosalind.indexing.worker")


async def run_worker() -> None:
    client = await Client.connect(
        settings.temporal_address,
        namespace=settings.temporal_namespace,
    )
    worker = Worker(
        client,
        task_queue=settings.temporal_task_queue,
        workflows=[
            IndexContentWorkflow,
            DeleteIndexedResourceWorkflow,
            ReindexWorkflow,
            ActivateProfilesWorkflow,
            ReconcileIndexingWorkflow,
        ],
        activities=[
            index_content,
            reindex_content,
            delete_indexed_resource,
            dispatch_indexing_outbox,
            list_reindex_candidates,
            activate_profiles,
            reconcile_environment,
        ],
    )
    logger.info(
        "worker_started",
        extra={
            "temporal_address": settings.temporal_address,
            "task_queue": settings.temporal_task_queue,
        },
    )
    await worker.run()


def main() -> None:
    configure_logging(settings.log_level, settings.log_format)
    asyncio.run(run_worker())


if __name__ == "__main__":
    main()
