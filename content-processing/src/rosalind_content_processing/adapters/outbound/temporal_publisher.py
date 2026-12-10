"""Publish content outbox events by starting downstream Temporal workflows.

Workflow ids are derived from stable business keys (falling back to the event
id) so duplicate dispatch cannot create a second logical workflow. An
already-started execution with the same id is successful duplicate delivery.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping

from temporalio.client import Client
from temporalio.common import WorkflowIDReusePolicy
from temporalio.exceptions import WorkflowAlreadyStartedError

from rosalind_content_processing.config import settings

WorkflowIdBuilder = Callable[[Mapping[str, object], str], str]

_client: Client | None = None
_client_lock = asyncio.Lock()


async def get_temporal_client() -> Client:
    global _client
    if _client is None:
        async with _client_lock:
            if _client is None:
                _client = await Client.connect(
                    settings.temporal_address,
                    namespace=settings.temporal_namespace,
                )
    return _client


class TemporalEventPublisher:
    def __init__(
        self,
        client: Client,
        *,
        id_prefix: str,
        task_queue: str,
        workflow_types: Mapping[str, str | None],
        workflow_id_builder: WorkflowIdBuilder | None = None,
    ) -> None:
        self._client = client
        self._id_prefix = id_prefix
        self._task_queue = task_queue
        self._workflow_types = dict(workflow_types)
        self._workflow_id_builder = workflow_id_builder or self._default_workflow_id

    def _default_workflow_id(
        self, event: Mapping[str, object], workflow_type: str
    ) -> str:
        return f"{self._id_prefix}:{event.get('event_id')}"

    async def publish(self, event: dict[str, object]) -> None:
        event_type = event.get("event_type")
        if not isinstance(event_type, str):
            raise ValueError("event is missing event_type")
        workflow_type = self._workflow_types.get(event_type)
        if workflow_type is None:
            return
        workflow_id = self._workflow_id_builder(event, workflow_type)
        try:
            await self._client.start_workflow(
                workflow_type,
                event,
                id=workflow_id,
                task_queue=self._task_queue,
                id_reuse_policy=WorkflowIDReusePolicy.ALLOW_DUPLICATE_FAILED_ONLY,
            )
        except WorkflowAlreadyStartedError:
            return
