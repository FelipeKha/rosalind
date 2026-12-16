"""Indexing Temporal worker bootstrap.

Normal content indexing runs on the ``indexing`` queue. Reindexing, profile
activation, reconciliation and reprocessing run on a separate ``maintenance``
queue so backfills cannot starve new-email work.
"""

from __future__ import annotations

import asyncio
import logging
from concurrent.futures import ThreadPoolExecutor

from temporalio.client import Client
from temporalio.worker import Worker

from rosalind_indexing.config import settings
from rosalind_indexing.logging import configure_logging
from rosalind_indexing.observability import configure_metrics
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
    ReprocessEnvironmentWorkflow,
)

logger = logging.getLogger("rosalind.indexing.worker")


async def run_worker() -> None:
    client = await Client.connect(
        settings.temporal_address,
        namespace=settings.temporal_namespace,
    )
    with ThreadPoolExecutor(max_workers=16) as executor:
        indexing_worker = Worker(
            client,
            task_queue=settings.temporal_task_queue,
            workflows=[IndexContentWorkflow, DeleteIndexedResourceWorkflow],
            activities=[
                index_content,
                delete_indexed_resource,
                dispatch_indexing_outbox,
            ],
            activity_executor=executor,
        )
        maintenance_worker = Worker(
            client,
            task_queue=settings.maintenance_task_queue,
            workflows=[
                ReindexWorkflow,
                ActivateProfilesWorkflow,
                ReconcileIndexingWorkflow,
                ReprocessEnvironmentWorkflow,
            ],
            activities=[
                list_reindex_candidates,
                reindex_content,
                activate_profiles,
                reconcile_environment,
            ],
            activity_executor=executor,
        )
        logger.info(
            "worker_started",
            extra={
                "temporal_address": settings.temporal_address,
                "task_queue": settings.temporal_task_queue,
                "maintenance_task_queue": settings.maintenance_task_queue,
            },
        )
        await asyncio.gather(indexing_worker.run(), maintenance_worker.run())


def main() -> None:
    configure_logging(settings.log_level, settings.log_format)
    configure_metrics(
        enabled=settings.metrics_enabled,
        port=settings.metrics_port if settings.metrics_enabled else None,
        namespace="rosalind_indexing",
    )
    asyncio.run(run_worker())


if __name__ == "__main__":
    main()
