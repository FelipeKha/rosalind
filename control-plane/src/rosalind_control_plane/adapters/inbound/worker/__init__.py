"""Temporal migration worker bootstrap."""

from __future__ import annotations

import asyncio
import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

from temporalio.client import (
    Client,
    Schedule,
    ScheduleActionStartWorkflow,
    ScheduleAlreadyRunningError,
    ScheduleIntervalSpec,
    ScheduleOverlapPolicy,
    SchedulePolicy,
    ScheduleSpec,
)
from temporalio.worker import Worker

from rosalind_control_plane.composition import build_mail_provisioning_service
from rosalind_control_plane.config import settings
from rosalind_control_plane.logging import configure_logging
from rosalind_control_plane.orchestration.activities import (
    delete_mail_environment,
    ensure_data_environment,
    ensure_source_credential,
    inspect_mail_server,
    list_mail_signups,
    migrate_environment,
    provision_mail_environment,
    reconnect_ready_mail_routes,
    restart_mail_server,
    resume_mail_environment,
    start_source_sync,
    suspend_mail_environment,
    upgrade_mail_environments,
)
from rosalind_control_plane.orchestration.workflows import (
    DatabaseMigrationWorkflow,
    DeleteMailEnvironmentWorkflow,
    InspectMailServerWorkflow,
    MigrationReleaseWorkflow,
    PrepareIngestionWorkflow,
    ProvisionMailEnvironmentWorkflow,
    ReconcileMailEnvironmentsWorkflow,
    RestartMailServerWorkflow,
    ResumeMailEnvironmentWorkflow,
    SuspendMailEnvironmentWorkflow,
)

logger = logging.getLogger("rosalind.control_plane.worker")


async def _ensure_reconcile_schedule(client: Client) -> None:
    try:
        await client.create_schedule(
            "reconcile-mail-environments",
            Schedule(
                action=ScheduleActionStartWorkflow(
                    ReconcileMailEnvironmentsWorkflow.run,
                    id="reconcile-mail-environments",
                    task_queue=settings.temporal_task_queue,
                ),
                spec=ScheduleSpec(
                    intervals=[
                        ScheduleIntervalSpec(
                            every=timedelta(
                                seconds=settings.mail_reconcile_interval_seconds
                            )
                        )
                    ]
                ),
                policy=SchedulePolicy(overlap=ScheduleOverlapPolicy.SKIP),
            ),
        )
        logger.info("reconcile_schedule_created")
    except ScheduleAlreadyRunningError:
        logger.info("reconcile_schedule_exists")


async def _reconnect_ready_routes_on_startup() -> None:
    try:
        count = await asyncio.to_thread(
            lambda: build_mail_provisioning_service().reconnect_ready_routes()
        )
        logger.info("startup_mail_routes_reconnected", extra={"count": count})
    except Exception:
        logger.exception("startup_mail_route_reconcile_failed")


async def run_worker() -> None:
    client = await Client.connect(
        settings.temporal_address,
        namespace=settings.temporal_namespace,
    )
    await _ensure_reconcile_schedule(client)
    await _reconnect_ready_routes_on_startup()
    with ThreadPoolExecutor(max_workers=8) as executor:
        worker = Worker(
            client,
            task_queue=settings.temporal_task_queue,
            workflows=[
                MigrationReleaseWorkflow,
                DatabaseMigrationWorkflow,
                ProvisionMailEnvironmentWorkflow,
                PrepareIngestionWorkflow,
                InspectMailServerWorkflow,
                RestartMailServerWorkflow,
                SuspendMailEnvironmentWorkflow,
                ResumeMailEnvironmentWorkflow,
                DeleteMailEnvironmentWorkflow,
                ReconcileMailEnvironmentsWorkflow,
            ],
            activities=[
                migrate_environment,
                provision_mail_environment,
                suspend_mail_environment,
                resume_mail_environment,
                delete_mail_environment,
                list_mail_signups,
                reconnect_ready_mail_routes,
                upgrade_mail_environments,
                ensure_data_environment,
                ensure_source_credential,
                start_source_sync,
                inspect_mail_server,
                restart_mail_server,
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
