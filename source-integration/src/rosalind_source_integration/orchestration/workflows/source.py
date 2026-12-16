"""Long-running source account synchronisation workflow.

Runs the initial sync once, then loops: incremental sync → capture pending raw
messages → dispatch outbox events → sleep. ``pause``/``resume``/``stop`` signals
make the loop operator-controllable. Workflow history carries identifiers only.
"""

from __future__ import annotations

from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy

from rosalind_source_integration.orchestration.contracts import (
    CapturePendingInput,
    DispatchOutboxInput,
    EnsureSourceAccountInput,
    IncrementalSyncInput,
    InitialSyncInput,
    SourceAccountInput,
)

with workflow.unsafe.imports_passed_through():
    from rosalind_source_integration.orchestration.activities.source import (
        capture_pending,
        dispatch_outbox,
        ensure_source_account,
        sync_incremental,
        sync_initial,
    )

_RETRY = RetryPolicy(
    maximum_attempts=5,
    initial_interval=timedelta(seconds=5),
    backoff_coefficient=2.0,
)


@workflow.defn
class SourceAccountWorkflow:
    def __init__(self) -> None:
        self._paused = False
        self._stopped = False
        self._sync_now = False

    @workflow.run
    async def run(self, request: SourceAccountInput) -> None:
        resolved = await workflow.execute_activity(
            ensure_source_account,
            EnsureSourceAccountInput(
                environment_id=request.environment_id,
                account_id=request.account_id,
            ),
            start_to_close_timeout=timedelta(minutes=5),
            retry_policy=_RETRY,
        )
        source_account_id = resolved.source_account_id

        await workflow.execute_activity(
            sync_initial,
            InitialSyncInput(
                environment_id=request.environment_id,
                account_id=request.account_id,
                source_account_id=source_account_id,
            ),
            start_to_close_timeout=timedelta(hours=2),
            retry_policy=_RETRY,
        )

        while not self._stopped:
            await workflow.wait_condition(lambda: not self._paused or self._stopped)
            if self._stopped:
                break

            self._sync_now = False
            await workflow.execute_activity(
                sync_incremental,
                IncrementalSyncInput(
                    environment_id=request.environment_id,
                    account_id=request.account_id,
                    source_account_id=source_account_id,
                ),
                start_to_close_timeout=timedelta(minutes=30),
                retry_policy=_RETRY,
            )
            await workflow.execute_activity(
                capture_pending,
                CapturePendingInput(
                    environment_id=request.environment_id,
                    account_id=request.account_id,
                    source_account_id=source_account_id,
                ),
                start_to_close_timeout=timedelta(minutes=30),
                retry_policy=_RETRY,
            )
            await workflow.execute_activity(
                dispatch_outbox,
                DispatchOutboxInput(
                    environment_id=request.environment_id,
                    account_id=request.account_id,
                ),
                start_to_close_timeout=timedelta(minutes=5),
                retry_policy=_RETRY,
            )
            if self._stopped:
                break
            try:
                await workflow.wait_condition(
                    lambda: self._sync_now or self._stopped,
                    timeout=timedelta(seconds=request.poll_seconds),
                )
            except TimeoutError:
                pass

    @workflow.signal
    def pause(self) -> None:
        self._paused = True

    @workflow.signal
    def resume(self) -> None:
        self._paused = False

    @workflow.signal
    def stop(self) -> None:
        self._stopped = True

    @workflow.signal
    def sync_now(self) -> None:
        self._sync_now = True
