"""Durable reconciliation of signed-up accounts without a mail environment."""

from __future__ import annotations

from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import WorkflowAlreadyStartedError

from rosalind_control_plane.orchestration.contracts import MailProvisionInput

with workflow.unsafe.imports_passed_through():
    from rosalind_control_plane.orchestration.activities.mail import (
        reconnect_ready_mail_routes,
        upgrade_mail_environments,
    )
    from rosalind_control_plane.orchestration.activities.signups import (
        list_mail_signups,
    )
    from rosalind_control_plane.orchestration.workflows.mail import (
        ProvisionMailEnvironmentWorkflow,
    )

_ACTIVITY_TIMEOUT = timedelta(minutes=5)
_UPGRADE_TIMEOUT = timedelta(minutes=30)
_RETRY = RetryPolicy(
    maximum_attempts=3,
    initial_interval=timedelta(seconds=2),
    backoff_coefficient=2.0,
)


@workflow.defn
class ReconcileMailEnvironmentsWorkflow:
    @workflow.run
    async def run(self) -> int:
        reconnected = await workflow.execute_activity(
            reconnect_ready_mail_routes,
            start_to_close_timeout=_ACTIVITY_TIMEOUT,
            retry_policy=_RETRY,
        )
        workflow.logger.info("mail_routes_reconciled count=%d", reconnected)

        upgraded = await workflow.execute_activity(
            upgrade_mail_environments,
            start_to_close_timeout=_UPGRADE_TIMEOUT,
            retry_policy=_RETRY,
        )
        workflow.logger.info("mail_environments_upgraded count=%d", upgraded)

        requests = await workflow.execute_activity(
            list_mail_signups,
            start_to_close_timeout=_ACTIVITY_TIMEOUT,
            retry_policy=_RETRY,
        )
        started = 0
        for request in requests:
            try:
                await workflow.start_child_workflow(
                    ProvisionMailEnvironmentWorkflow.run,
                    request,
                    id=_workflow_id(request),
                    parent_close_policy=workflow.ParentClosePolicy.ABANDON,
                )
                started += 1
            except WorkflowAlreadyStartedError:
                pass
        workflow.logger.info("mail_reconcile_started count=%d", started)
        return started


def _workflow_id(request: MailProvisionInput) -> str:
    return f"provision-mail:{request.account_id}"
