"""Minimal workflow used to verify the Temporal worker wiring."""

from __future__ import annotations

from datetime import timedelta

from temporalio import workflow

from rosalind_source_integration.orchestration.contracts import PingInput, PingResult

with workflow.unsafe.imports_passed_through():
    from rosalind_source_integration.orchestration.activities.ping import ping


@workflow.defn
class PingWorkflow:
    @workflow.run
    async def run(self, payload: PingInput) -> PingResult:
        return await workflow.execute_activity(
            ping,
            payload.message,
            start_to_close_timeout=timedelta(seconds=10),
        )
