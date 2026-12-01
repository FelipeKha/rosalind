"""Temporal worker bootstrap."""

from __future__ import annotations

import asyncio
import logging

from temporalio.client import Client
from temporalio.worker import Worker

from rosalind_source_integration.config import settings
from rosalind_source_integration.logging import configure_logging
from rosalind_source_integration.orchestration.activities import ping
from rosalind_source_integration.orchestration.workflows import PingWorkflow

logger = logging.getLogger("rosalind.source_integration.worker")


async def run_worker() -> None:
    client = await Client.connect(
        settings.temporal_address,
        namespace=settings.temporal_namespace,
    )
    worker = Worker(
        client,
        task_queue=settings.temporal_task_queue_jmap_io,
        workflows=[PingWorkflow],
        activities=[ping],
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
    asyncio.run(run_worker())


if __name__ == "__main__":
    main()
