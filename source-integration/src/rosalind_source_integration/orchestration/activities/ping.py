"""Minimal activity used to verify the Temporal worker wiring."""

from __future__ import annotations

from temporalio import activity

from rosalind_source_integration.orchestration.contracts import PingResult


@activity.defn
async def ping(message: str) -> PingResult:
    return PingResult(message=f"pong:{message}")
