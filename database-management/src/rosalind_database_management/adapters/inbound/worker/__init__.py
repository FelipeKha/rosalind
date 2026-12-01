"""Temporal migration worker bootstrap."""

from __future__ import annotations

import asyncio
import logging

from temporalio.client import Client
from temporalio.worker import Worker

from rosalind_database_management.config import settings
from rosalind_database_management.logging import configure_logging
from rosalind_database_management.orchestration.activities import migrate_environment
from rosalind_database_management.orchestration.workflows import (
    DatabaseMigrationWorkflow,
    MigrationReleaseWorkflow,
)

logger = logging.getLogger("rosalind.database_management.worker")


async def run_worker() -> None:
    client = await Client.connect(
        settings.temporal_address,
        namespace=settings.temporal_namespace,
    )
    worker = Worker(
        client,
        task_queue=settings.temporal_task_queue,
        workflows=[MigrationReleaseWorkflow, DatabaseMigrationWorkflow],
        activities=[migrate_environment],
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
