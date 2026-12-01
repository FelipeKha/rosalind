"""Publish outbox events by starting downstream Temporal workflows.

Handing an event to Temporal is the durable handoff: the downstream workflow
execution id is derived from the event id, so a retried relay cannot create a
duplicate execution. Event types with no downstream workflow are treated as
delivered (they require no content work).
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping

from temporalio.client import Client

from rosalind_source_integration.config import settings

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
    ) -> None:
        self._client = client
        self._id_prefix = id_prefix
        self._task_queue = task_queue
        self._workflow_types = dict(workflow_types)

    async def publish(self, event: dict[str, object]) -> None:
        event_type = event.get("event_type")
        if not isinstance(event_type, str):
            raise ValueError("event is missing event_type")
        workflow_type = self._workflow_types.get(event_type)
        if workflow_type is None:
            return
        event_id = event.get("event_id")
        if not isinstance(event_id, str):
            raise ValueError("event is missing event_id")
        await self._client.start_workflow(
            workflow_type,
            event,
            id=f"{self._id_prefix}:{event_id}",
            task_queue=self._task_queue,
        )
