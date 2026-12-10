"""Content-free audit events for MCP authorization and tool calls."""

from __future__ import annotations

import logging
import uuid

__all__ = ["record_audit"]

_LOGGER = logging.getLogger("rosalind_mcp.audit")


def record_audit(
    event: str,
    *,
    request_id: uuid.UUID,
    account_id: uuid.UUID,
    connection_id: uuid.UUID,
    oauth_client_id: str,
    tool: str,
    scope: str,
    decision: str,
    result_count: int | None = None,
    latency_ms: int | None = None,
    failure_category: str | None = None,
) -> None:
    extra: dict[str, object] = {
        "request_id": str(request_id),
        "account_id": str(account_id),
        "connection_id": str(connection_id),
        "oauth_client_id": oauth_client_id,
        "tool": tool,
        "scope": scope,
        "decision": decision,
    }
    if result_count is not None:
        extra["result_count"] = result_count
    if latency_ms is not None:
        extra["latency_ms"] = latency_ms
    if failure_category is not None:
        extra["failure_category"] = failure_category
    _LOGGER.info(event, extra=extra)
