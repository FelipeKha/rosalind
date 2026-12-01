"""Durable orchestration for a migration release.

``MigrationReleaseWorkflow`` runs one ``DatabaseMigrationWorkflow`` per target
environment. Each child applies the plan in dependency order under the database
advisory lock. Workflow payloads carry identifiers and revisions only.
"""

from __future__ import annotations

from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy

from rosalind_database_management.orchestration.contracts import (
    EnvironmentMigrationInput,
    EnvironmentMigrationOutcome,
    ReleaseInput,
    ReleaseOutcome,
)

with workflow.unsafe.imports_passed_through():
    from rosalind_database_management.orchestration.activities.migrate import (
        migrate_environment,
    )

_ACTIVITY_TIMEOUT = timedelta(minutes=30)
_HEARTBEAT_TIMEOUT = timedelta(minutes=2)
_RETRY = RetryPolicy(
    maximum_attempts=3,
    initial_interval=timedelta(seconds=2),
    backoff_coefficient=2.0,
)


@workflow.defn
class DatabaseMigrationWorkflow:
    @workflow.run
    async def run(
        self, request: EnvironmentMigrationInput
    ) -> EnvironmentMigrationOutcome:
        return await workflow.execute_activity(
            migrate_environment,
            request,
            start_to_close_timeout=_ACTIVITY_TIMEOUT,
            heartbeat_timeout=_HEARTBEAT_TIMEOUT,
            retry_policy=_RETRY,
        )


@workflow.defn
class MigrationReleaseWorkflow:
    @workflow.run
    async def run(self, request: ReleaseInput) -> ReleaseOutcome:
        outcomes: list[EnvironmentMigrationOutcome] = []
        for environment_id in request.environment_ids:
            outcome = await workflow.execute_child_workflow(
                DatabaseMigrationWorkflow.run,
                EnvironmentMigrationInput(
                    release_id=request.release_id,
                    environment_id=environment_id,
                    components=request.components,
                ),
                id=f"db-migration:{request.release_id}:{environment_id}",
            )
            outcomes.append(outcome)

        status = (
            "succeeded"
            if outcomes and all(item.status == "succeeded" for item in outcomes)
            else "failed"
            if not outcomes
            else "partial"
        )
        return ReleaseOutcome(
            release_id=request.release_id,
            status=status,
            environments=tuple(outcomes),
        )
