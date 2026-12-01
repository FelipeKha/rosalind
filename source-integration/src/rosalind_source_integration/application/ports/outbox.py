"""Durable downstream handoff port."""

from __future__ import annotations

from typing import Protocol

from rosalind_source_integration.domain import OutboxEvent


class OutboxPublisher(Protocol):
    async def publish(self, event: OutboxEvent) -> None: ...
