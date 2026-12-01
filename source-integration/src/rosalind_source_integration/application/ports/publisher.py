"""Durable downstream event publisher port."""

from __future__ import annotations

from typing import Protocol


class EventPublisher(Protocol):
    async def publish(self, event: dict[str, object]) -> None:
        """Publish one encoded event envelope. Raise to trigger a retry."""
