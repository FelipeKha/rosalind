"""Temporal worker bootstrap."""

from __future__ import annotations

import asyncio
import logging
from concurrent.futures import ThreadPoolExecutor

from temporalio.client import Client
from temporalio.worker import Worker

from rosalind_source_integration.config import settings
from rosalind_source_integration.logging import configure_logging
from rosalind_source_integration.observability import configure_metrics
from rosalind_source_integration.orchestration.activities import (
    capture_pending,
    dispatch_outbox,
    ensure_source_account,
    ping,
    sync_incremental,
    sync_initial,
)
from rosalind_source_integration.orchestration.workflows import (
    PingWorkflow,
    SourceAccountWorkflow,
)

logger = logging.getLogger("rosalind.source_integration.worker")


async def run_worker() -> None:
    client = await Client.connect(
        settings.temporal_address,
        namespace=settings.temporal_namespace,
    )
    with ThreadPoolExecutor(max_workers=8) as executor:
        worker = Worker(
            client,
            task_queue=settings.temporal_task_queue_jmap_io,
            workflows=[PingWorkflow, SourceAccountWorkflow],
            activities=[
                ping,
                ensure_source_account,
                sync_initial,
                sync_incremental,
                capture_pending,
                dispatch_outbox,
            ],
            activity_executor=executor,
        )
        logger.info(
            "worker_started",
            extra={
                "temporal_address": settings.temporal_address,
                "task_queue": settings.temporal_task_queue_jmap_io,
            },
        )
        await worker.run()


def main() -> None:
    configure_logging(settings.log_level, settings.log_format)
    configure_metrics(
        enabled=settings.metrics_enabled,
        port=settings.metrics_port if settings.metrics_enabled else None,
        namespace="rosalind_source_integration",
    )
    asyncio.run(run_worker())


if __name__ == "__main__":
    main()
