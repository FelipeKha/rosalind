"""Workflows for inspecting and manually restarting a mail server."""

from __future__ import annotations

from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy

from rosalind_control_plane.orchestration.contracts import (
    MailServerStatusInput,
    MailServerStatusOutcome,
    RestartMailServerInput,
)

with workflow.unsafe.imports_passed_through():
    from rosalind_control_plane.orchestration.activities.mail_server import (
        inspect_mail_server,
        restart_mail_server,
    )

_RETRY = RetryPolicy(
    maximum_attempts=2,
    initial_interval=timedelta(seconds=2),
    backoff_coefficient=2.0,
)


@workflow.defn
class InspectMailServerWorkflow:
    @workflow.run
    async def run(self, request: MailServerStatusInput) -> MailServerStatusOutcome:
        return await workflow.execute_activity(
            inspect_mail_server,
            request,
            start_to_close_timeout=timedelta(seconds=60),
            retry_policy=RetryPolicy(maximum_attempts=1),
        )


@workflow.defn
class RestartMailServerWorkflow:
    @workflow.run
    async def run(self, request: RestartMailServerInput) -> MailServerStatusOutcome:
        return await workflow.execute_activity(
            restart_mail_server,
            request,
            start_to_close_timeout=timedelta(minutes=10),
            retry_policy=_RETRY,
        )
