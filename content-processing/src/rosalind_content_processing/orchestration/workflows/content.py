"""Content-processing workflows.

Started by the source-integration outbox relay with the encoded event envelope.
Process one captured email, or purge derived content on permanent deletion.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from temporalio import workflow
from temporalio.common import RetryPolicy

from rosalind_content_processing.orchestration.contracts import (
    DispatchOutboxInput,
    ProcessActivityOutcome,
    ProcessEmailInput,
    PurgeEmailInput,
)

with workflow.unsafe.imports_passed_through():
    from rosalind_contracts import (
        EmailDestroyed,
        EventType,
        RawCaptured,
        decode_event,
    )

    from rosalind_content_processing.orchestration.activities.content import (
        dispatch_content_outbox,
        process_email_content,
        purge_email_content,
    )

_RETRY = RetryPolicy(
    maximum_attempts=3,
    initial_interval=timedelta(seconds=5),
    backoff_coefficient=2.0,
)


@workflow.defn
class ProcessEmailWorkflow:
    @workflow.run
    async def run(self, event: dict[str, Any]) -> ProcessActivityOutcome:
        decoded = decode_event(event)
        if decoded.envelope.event_type is not EventType.SOURCE_EMAIL_RAW_CAPTURED:
            raise ValueError(f"unexpected event {decoded.envelope.event_type}")
        payload = decoded.payload
        if not isinstance(payload, RawCaptured):
            raise ValueError("unexpected payload for raw_captured")
        resource_id = decoded.envelope.resource_id
        if resource_id is None:
            raise ValueError("raw_captured event is missing resource_id")

        outcome = await workflow.execute_activity(
            process_email_content,
            ProcessEmailInput(
                environment_id=decoded.envelope.environment_id,
                resource_id=resource_id,
                source_generation=payload.source_generation,
                source_content_hash=payload.source_content_hash,
            ),
            start_to_close_timeout=timedelta(minutes=30),
            retry_policy=_RETRY,
        )
        await workflow.execute_activity(
            dispatch_content_outbox,
            DispatchOutboxInput(environment_id=decoded.envelope.environment_id),
            start_to_close_timeout=timedelta(minutes=5),
            retry_policy=_RETRY,
        )
        return outcome


@workflow.defn
class DeleteEmailContentWorkflow:
    @workflow.run
    async def run(self, event: dict[str, Any]) -> None:
        decoded = decode_event(event)
        if decoded.envelope.event_type is not EventType.SOURCE_EMAIL_DESTROYED:
            raise ValueError(f"unexpected event {decoded.envelope.event_type}")
        payload = decoded.payload
        if not isinstance(payload, EmailDestroyed):
            raise ValueError("unexpected payload for destroyed")
        resource_id = decoded.envelope.resource_id
        if resource_id is None:
            raise ValueError("destroyed event is missing resource_id")

        await workflow.execute_activity(
            purge_email_content,
            PurgeEmailInput(
                environment_id=decoded.envelope.environment_id,
                resource_id=resource_id,
                source_generation=payload.source_generation,
                reason=payload.reason,
            ),
            start_to_close_timeout=timedelta(minutes=10),
            retry_policy=_RETRY,
        )
        await workflow.execute_activity(
            dispatch_content_outbox,
            DispatchOutboxInput(environment_id=decoded.envelope.environment_id),
            start_to_close_timeout=timedelta(minutes=5),
            retry_policy=_RETRY,
        )
