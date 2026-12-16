"""Content-processing Temporal worker bootstrap."""

from __future__ import annotations

import asyncio
import logging
from concurrent.futures import ThreadPoolExecutor

from temporalio.client import Client
from temporalio.worker import Worker

from rosalind_content_processing.config import settings
from rosalind_content_processing.logging import configure_logging
from rosalind_content_processing.observability import configure_metrics
from rosalind_content_processing.orchestration.activities import (
    dispatch_content_outbox,
    process_email_content,
    purge_email_content,
)
from rosalind_content_processing.orchestration.workflows import (
    DeleteEmailContentWorkflow,
    ProcessEmailWorkflow,
)

logger = logging.getLogger("rosalind.content_processing.worker")


async def run_worker() -> None:
    client = await Client.connect(
        settings.temporal_address,
        namespace=settings.temporal_namespace,
    )
    with ThreadPoolExecutor(max_workers=8) as executor:
        worker = Worker(
            client,
            task_queue=settings.temporal_task_queue,
            workflows=[ProcessEmailWorkflow, DeleteEmailContentWorkflow],
            activities=[
                process_email_content,
                purge_email_content,
                dispatch_content_outbox,
            ],
            activity_executor=executor,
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
    configure_metrics(
        enabled=settings.metrics_enabled,
        port=settings.metrics_port if settings.metrics_enabled else None,
        namespace="rosalind_content_processing",
    )
    asyncio.run(run_worker())


if __name__ == "__main__":
    main()
