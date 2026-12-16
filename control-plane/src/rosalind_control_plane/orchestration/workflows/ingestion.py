"""Prepare the account data environment and trigger email ingestion."""

from __future__ import annotations

from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy

from rosalind_control_plane.orchestration.contracts import (
    EnsureDataEnvironmentInput,
    EnsureSourceCredentialInput,
    PrepareIngestionInput,
    PrepareIngestionOutcome,
    StartSourceSyncInput,
)

with workflow.unsafe.imports_passed_through():
    from rosalind_control_plane.orchestration.activities.ingestion import (
        ensure_data_environment,
        ensure_source_credential,
        start_source_sync,
    )

_RETRY = RetryPolicy(
    maximum_attempts=3,
    initial_interval=timedelta(seconds=2),
    backoff_coefficient=2.0,
)


@workflow.defn
class PrepareIngestionWorkflow:
    @workflow.run
    async def run(self, request: PrepareIngestionInput) -> PrepareIngestionOutcome:
        environment = await workflow.execute_activity(
            ensure_data_environment,
            EnsureDataEnvironmentInput(account_id=request.account_id),
            start_to_close_timeout=timedelta(minutes=10),
            retry_policy=_RETRY,
        )
        credential = await workflow.execute_activity(
            ensure_source_credential,
            EnsureSourceCredentialInput(
                account_id=request.account_id,
                environment_id=environment.environment_id,
                mail_address=request.mail_address,
            ),
            start_to_close_timeout=timedelta(minutes=5),
            retry_policy=_RETRY,
        )
        sync = await workflow.execute_activity(
            start_source_sync,
            StartSourceSyncInput(
                account_id=request.account_id,
                environment_id=environment.environment_id,
                poll_seconds=request.poll_seconds,
            ),
            start_to_close_timeout=timedelta(minutes=2),
            retry_policy=_RETRY,
        )
        return PrepareIngestionOutcome(
            environment_id=environment.environment_id,
            mail_environment_id=credential.mail_environment_id,
            sync_status=sync.status,
        )
