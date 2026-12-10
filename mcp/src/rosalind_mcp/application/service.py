"""Connector use cases: authorize, enforce scope, call internal retrieval."""

from __future__ import annotations

import time
import uuid

from rosalind_contracts import SCOPE_EMAIL_READ, SCOPE_EMAIL_SEARCH
from rosalind_identity import VerifiedToken

from rosalind_mcp.application.authorize import ConnectorAuthorizer
from rosalind_mcp.application.ports import InternalRetrievalClient, SearchInput
from rosalind_mcp.audit import record_audit
from rosalind_mcp.domain.connector import ConnectorContext, InsufficientScope

__all__ = ["ConnectorService"]


class ConnectorService:
    def __init__(
        self,
        *,
        authorizer: ConnectorAuthorizer,
        retrieval: InternalRetrievalClient,
    ) -> None:
        self._authorizer = authorizer
        self._retrieval = retrieval

    def search_emails(
        self, token: VerifiedToken, request: SearchInput, *, request_id: uuid.UUID
    ) -> dict[str, object]:
        context = self._authorizer.authorize(token)
        _require_scope(context, SCOPE_EMAIL_SEARCH)
        started = time.monotonic()
        try:
            result = self._retrieval.search(context, request, request_id=request_id)
        except Exception:
            _audit_failure(
                context, request_id, "search_emails", SCOPE_EMAIL_SEARCH, started
            )
            raise
        result = _sanitize(result)
        record_audit(
            "mcp.tool.search_emails",
            request_id=request_id,
            account_id=context.account_id,
            connection_id=context.connection_id,
            oauth_client_id=context.oauth_client_id,
            tool="search_emails",
            scope=SCOPE_EMAIL_SEARCH,
            decision="allow",
            result_count=_result_count(result),
            latency_ms=_elapsed_ms(started),
        )
        return result

    def get_email(
        self, token: VerifiedToken, resource_id: uuid.UUID, *, request_id: uuid.UUID
    ) -> dict[str, object] | None:
        context = self._authorizer.authorize(token)
        _require_scope(context, SCOPE_EMAIL_READ)
        started = time.monotonic()
        try:
            result = self._retrieval.get_email(
                context, resource_id, request_id=request_id
            )
        except Exception:
            _audit_failure(context, request_id, "get_email", SCOPE_EMAIL_READ, started)
            raise
        if result is not None:
            result = _sanitize(result)
        record_audit(
            "mcp.tool.get_email",
            request_id=request_id,
            account_id=context.account_id,
            connection_id=context.connection_id,
            oauth_client_id=context.oauth_client_id,
            tool="get_email",
            scope=SCOPE_EMAIL_READ,
            decision="allow" if result is not None else "deny",
            result_count=1 if result is not None else 0,
            latency_ms=_elapsed_ms(started),
            failure_category=None if result is not None else "not_found",
        )
        return result


def _require_scope(context: ConnectorContext, scope: str) -> None:
    if scope not in context.scopes:
        raise InsufficientScope(scope)


def _result_count(result: dict[str, object]) -> int:
    results = result.get("results")
    return len(results) if isinstance(results, list) else 0


def _audit_failure(
    context: ConnectorContext,
    request_id: uuid.UUID,
    tool: str,
    scope: str,
    started: float,
) -> None:
    record_audit(
        f"mcp.tool.{tool}",
        request_id=request_id,
        account_id=context.account_id,
        connection_id=context.connection_id,
        oauth_client_id=context.oauth_client_id,
        tool=tool,
        scope=scope,
        decision="error",
        latency_ms=_elapsed_ms(started),
        failure_category="retrieval_error",
    )


def _elapsed_ms(started: float) -> int:
    return int((time.monotonic() - started) * 1000)


def _sanitize(result: dict[str, object]) -> dict[str, object]:
    """Drop internal-only identifiers before returning to an external client.

    Resource, chunk and thread ids stay because the client needs them for
    citations and follow-up reads.
    """
    sanitized = {
        key: value
        for key, value in result.items()
        if key not in {"environment_id", "source_account_id"}
    }
    results = result.get("results")
    if isinstance(results, list):
        sanitized["results"] = [
            {key: value for key, value in item.items() if key != "source_account_id"}
            if isinstance(item, dict)
            else item
            for item in results
        ]
    return sanitized
