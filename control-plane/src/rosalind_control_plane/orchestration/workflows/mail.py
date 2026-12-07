"""Durable workflows for mail-environment lifecycle.

Each workflow runs one idempotent activity. Payloads carry identifiers and
non-sensitive configuration only; credentials and message content never enter
workflow history.
"""

from __future__ import annotations

from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy

from rosalind_control_plane.orchestration.contracts import (
    MailEnvironmentOutcome,
    MailLifecycleInput,
    MailProvisionInput,
)

with workflow.unsafe.imports_passed_through():
    from rosalind_control_plane.orchestration.activities.mail import (
        delete_mail_environment,
        provision_mail_environment,
        resume_mail_environment,
        suspend_mail_environment,
    )

_ACTIVITY_TIMEOUT = timedelta(minutes=30)
_HEARTBEAT_TIMEOUT = timedelta(minutes=2)
_RETRY = RetryPolicy(
    maximum_attempts=3,
    initial_interval=timedelta(seconds=2),
    backoff_coefficient=2.0,
)


@workflow.defn
class ProvisionMailEnvironmentWorkflow:
    @workflow.run
    async def run(self, request: MailProvisionInput) -> MailEnvironmentOutcome:
        return await workflow.execute_activity(
            provision_mail_environment,
            request,
            start_to_close_timeout=_ACTIVITY_TIMEOUT,
            heartbeat_timeout=_HEARTBEAT_TIMEOUT,
            retry_policy=_RETRY,
        )


@workflow.defn
class SuspendMailEnvironmentWorkflow:
    @workflow.run
    async def run(self, request: MailLifecycleInput) -> MailEnvironmentOutcome:
        return await workflow.execute_activity(
            suspend_mail_environment,
            request,
            start_to_close_timeout=_ACTIVITY_TIMEOUT,
            heartbeat_timeout=_HEARTBEAT_TIMEOUT,
            retry_policy=_RETRY,
        )


@workflow.defn
class ResumeMailEnvironmentWorkflow:
    @workflow.run
    async def run(self, request: MailLifecycleInput) -> MailEnvironmentOutcome:
        return await workflow.execute_activity(
            resume_mail_environment,
            request,
            start_to_close_timeout=_ACTIVITY_TIMEOUT,
            heartbeat_timeout=_HEARTBEAT_TIMEOUT,
            retry_policy=_RETRY,
        )


@workflow.defn
class DeleteMailEnvironmentWorkflow:
    @workflow.run
    async def run(self, request: MailLifecycleInput) -> MailEnvironmentOutcome:
        return await workflow.execute_activity(
            delete_mail_environment,
            request,
            start_to_close_timeout=_ACTIVITY_TIMEOUT,
            heartbeat_timeout=_HEARTBEAT_TIMEOUT,
            retry_policy=_RETRY,
        )
