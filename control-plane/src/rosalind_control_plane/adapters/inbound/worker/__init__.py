"""Temporal migration worker bootstrap."""

from __future__ import annotations

import asyncio
import logging
from concurrent.futures import ThreadPoolExecutor

from temporalio.client import Client
from temporalio.worker import Worker

from rosalind_control_plane.config import settings
from rosalind_control_plane.logging import configure_logging
from rosalind_control_plane.orchestration.activities import (
    delete_mail_environment,
    migrate_environment,
    provision_mail_environment,
    resume_mail_environment,
    suspend_mail_environment,
)
from rosalind_control_plane.orchestration.workflows import (
    DatabaseMigrationWorkflow,
    DeleteMailEnvironmentWorkflow,
    MigrationReleaseWorkflow,
    ProvisionMailEnvironmentWorkflow,
    ResumeMailEnvironmentWorkflow,
    SuspendMailEnvironmentWorkflow,
)

logger = logging.getLogger("rosalind.control_plane.worker")


async def run_worker() -> None:
    client = await Client.connect(
        settings.temporal_address,
        namespace=settings.temporal_namespace,
    )
    with ThreadPoolExecutor(max_workers=8) as executor:
        worker = Worker(
            client,
            task_queue=settings.temporal_task_queue,
            workflows=[
                MigrationReleaseWorkflow,
                DatabaseMigrationWorkflow,
                ProvisionMailEnvironmentWorkflow,
                SuspendMailEnvironmentWorkflow,
                ResumeMailEnvironmentWorkflow,
                DeleteMailEnvironmentWorkflow,
            ],
            activities=[
                migrate_environment,
                provision_mail_environment,
                suspend_mail_environment,
                resume_mail_environment,
                delete_mail_environment,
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
    asyncio.run(run_worker())


if __name__ == "__main__":
    main()
