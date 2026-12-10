"""Content-free audit events for connector authorization and retrieval.

Records identifiers, decisions and counts only. Never pass subjects, addresses,
query text, snippets, bodies, tokens, assertions or credentials to this module.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Iterable

__all__ = ["record_audit"]

_LOGGER = logging.getLogger("rosalind_retrieval.audit")


def record_audit(
    event: str,
    *,
    request_id: uuid.UUID | str,
    account_id: uuid.UUID | str,
    connection_id: uuid.UUID | str,
    oauth_client_id: str,
    tool: str,
    scope: str,
    decision: str,
    resource_ids: Iterable[uuid.UUID | str] = (),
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
        "resource_ids": [str(item) for item in resource_ids],
    }
    if result_count is not None:
        extra["result_count"] = result_count
    if latency_ms is not None:
        extra["latency_ms"] = latency_ms
    if failure_category is not None:
        extra["failure_category"] = failure_category
    _LOGGER.info(event, extra=extra)
