"""Async Stalwart/JMAP client.

Implements the source-neutral ``SourceConnector`` port. Reads only: no JMAP
method that creates, updates, moves, or destroys mail is implemented here.
"""

from __future__ import annotations

import logging
import ssl
from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import replace
from typing import Any
from urllib.parse import quote, urlsplit, urlunsplit

import httpx

from rosalind_source_integration.adapters.outbound.jmap.errors import (
    JmapAuthError,
    JmapConnectionError,
    JmapMethodError,
    JmapProtocolError,
)
from rosalind_source_integration.adapters.outbound.jmap.models import (
    CORE_CAPABILITY,
    MAIL_CAPABILITY,
    JmapSession,
    parse_changes,
    parse_email,
    parse_mailbox,
    parse_query,
    parse_session,
)
from rosalind_source_integration.domain import (
    EmailPage,
    SourceCapabilities,
    SourceChangePage,
    SourceEmail,
    SourceMailbox,
)

logger = logging.getLogger("rosalind.source_integration.jmap")

JMAP_USING = (CORE_CAPABILITY, MAIL_CAPABILITY)

MAILBOX_PROPERTIES = (
    "id",
    "name",
    "parentId",
    "role",
    "sortOrder",
    "totalEmails",
    "unreadEmails",
)

EMAIL_PROPERTIES = (
    "id",
    "blobId",
    "threadId",
    "mailboxIds",
    "keywords",
    "receivedAt",
    "sentAt",
    "size",
    "hasAttachment",
    "subject",
    "sender",
    "from",
    "to",
    "cc",
    "bcc",
    "replyTo",
    "inReplyTo",
    "references",
    "messageId",
    "preview",
)


class JmapClient:
    """Read-only JMAP connector for a single source account."""

    def __init__(
        self,
        *,
        base_url: str,
        username: str,
        password: str,
        timeout_seconds: float = 30.0,
        verify_tls: bool = True,
        ca_bundle: str | None = None,
        client_cert: str | None = None,
        client_key: str | None = None,
        query_page_size: int = 100,
        max_get_batch: int = 100,
        max_message_bytes: int = 50 * 1024 * 1024,
        rewrite_session_urls: bool = True,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._rewrite_session_urls = rewrite_session_urls
        self._query_page_size = max(1, query_page_size)
        self._max_get_batch = max(1, max_get_batch)
        self._max_message_bytes = max(1, max_message_bytes)
        certificate = (client_cert, client_key) if client_cert and client_key else None
        verify: bool | ssl.SSLContext = verify_tls
        if ca_bundle or certificate is not None:
            context = (
                ssl.create_default_context(cafile=ca_bundle)
                if ca_bundle
                else (
                    ssl.create_default_context()
                    if verify_tls
                    else ssl._create_unverified_context()
                )
            )
            if certificate is not None:
                context.load_cert_chain(certfile=certificate[0], keyfile=certificate[1])
            verify = context
        self._client = httpx.AsyncClient(
            auth=httpx.BasicAuth(username, password),
            timeout=httpx.Timeout(timeout_seconds),
            verify=verify,
            cert=certificate if isinstance(verify, bool) else None,
            follow_redirects=True,
            transport=transport,
        )
        self._session: JmapSession | None = None

    async def __aenter__(self) -> JmapClient:
        return self

    async def __aexit__(self, *args: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._client.aclose()

    async def discover(self) -> SourceCapabilities:
        """Fetch and validate the JMAP session resource."""
        if self._session is not None:
            return self._session.to_capabilities()

        try:
            response = await self._client.get(f"{self._base_url}/.well-known/jmap")
        except httpx.HTTPError as exc:
            raise JmapConnectionError(f"JMAP session discovery failed: {exc}") from exc

        _raise_for_status(response)
        try:
            payload = response.json()
        except ValueError as exc:
            raise JmapProtocolError("JMAP session was not JSON") from exc
        if not isinstance(payload, Mapping):
            raise JmapProtocolError("JMAP session was not a JSON object")

        session = parse_session(payload)
        if self._rewrite_session_urls:
            session = _rewrite_session_origin(session, self._base_url)
        self._session = session
        logger.info(
            "jmap_session_discovered",
            extra={
                "account_id": session.account_id,
                "capabilities": len(session.capabilities),
            },
        )
        return session.to_capabilities()

    async def get_mailboxes(self) -> Sequence[SourceMailbox]:
        session = await self._ensure_session()
        data = await self._request(
            "Mailbox/get",
            {
                "accountId": session.account_id,
                "ids": None,
                "properties": list(MAILBOX_PROPERTIES),
            },
        )
        items = data.get("list")
        if not isinstance(items, list):
            raise JmapProtocolError("Mailbox/get returned no list")
        return [parse_mailbox(item) for item in items if isinstance(item, Mapping)]

    async def get_mailbox_changes(self, since_state: str) -> SourceChangePage:
        session = await self._ensure_session()
        data = await self._request(
            "Mailbox/changes",
            {"accountId": session.account_id, "sinceState": since_state},
        )
        return parse_changes(data, "Mailbox")

    async def get_email_state(self) -> str:
        session = await self._ensure_session()
        data = await self._request(
            "Email/get",
            {"accountId": session.account_id, "ids": [], "properties": ["id"]},
        )
        state = data.get("state")
        if not isinstance(state, str) or not state:
            raise JmapProtocolError("Email/get returned no state")
        return state

    async def list_emails(self, *, position: int, limit: int) -> EmailPage:
        session = await self._ensure_session()
        bounded_limit = max(1, min(limit, self._query_page_size))
        data = await self._request(
            "Email/query",
            {
                "accountId": session.account_id,
                "filter": {},
                "sort": [{"property": "receivedAt", "isAscending": False}],
                "position": max(0, position),
                "limit": bounded_limit,
                "calculateTotal": True,
            },
        )
        return parse_query(data)

    async def get_emails(self, source_ids: Sequence[str]) -> Sequence[SourceEmail]:
        if not source_ids:
            return []
        session = await self._ensure_session()
        found: list[SourceEmail] = []
        for start in range(0, len(source_ids), self._max_get_batch):
            batch = list(source_ids[start : start + self._max_get_batch])
            data = await self._request(
                "Email/get",
                {
                    "accountId": session.account_id,
                    "ids": batch,
                    "properties": list(EMAIL_PROPERTIES),
                },
            )
            items = data.get("list")
            if not isinstance(items, list):
                continue
            found.extend(
                parse_email(item) for item in items if isinstance(item, Mapping)
            )
        return found

    async def get_email_changes(self, since_state: str) -> SourceChangePage:
        session = await self._ensure_session()
        data = await self._request(
            "Email/changes",
            {"accountId": session.account_id, "sinceState": since_state},
        )
        return parse_changes(data, "Email")

    async def download_raw_message(
        self, *, source_email_id: str, blob_id: str
    ) -> AsyncIterator[bytes]:
        """Stream the raw RFC 5322 message as opaque bytes.

        The service never parses this content; the caller computes a hash,
        enforces the size limit, and persists it as an object.
        """
        session = await self._ensure_session()
        url = _download_url(session, blob_id)
        total = 0
        try:
            async with self._client.stream("GET", url) as response:
                _raise_for_status(response)
                async for chunk in response.aiter_bytes():
                    total += len(chunk)
                    if total > self._max_message_bytes:
                        raise JmapProtocolError(
                            "raw message exceeds the configured maximum size"
                        )
                    yield chunk
        except httpx.HTTPError as exc:
            raise JmapConnectionError(f"raw message download failed: {exc}") from exc

        logger.info(
            "jmap_raw_message_downloaded",
            extra={
                "source_object_id": source_email_id,
                "bytes": total,
            },
        )

    async def _ensure_session(self) -> JmapSession:
        if self._session is None:
            await self.discover()
        if self._session is None:
            raise JmapProtocolError("JMAP session is unavailable")
        return self._session

    async def _request(
        self,
        method: str,
        arguments: Mapping[str, Any],
        *,
        using: Sequence[str] | None = None,
    ) -> dict[str, Any]:
        session = await self._ensure_session()
        call_id = "c0"
        body = {
            "using": list(using or JMAP_USING),
            "methodCalls": [[method, dict(arguments), call_id]],
        }
        try:
            response = await self._client.post(session.api_url, json=body)
        except httpx.HTTPError as exc:
            raise JmapConnectionError(f"JMAP request failed: {exc}") from exc

        _raise_for_status(response)
        try:
            payload = response.json()
        except ValueError as exc:
            raise JmapProtocolError("JMAP response was not JSON") from exc
        if not isinstance(payload, Mapping):
            raise JmapProtocolError("JMAP response was not a JSON object")

        responses = payload.get("methodResponses")
        if not isinstance(responses, list) or len(responses) != 1:
            raise JmapProtocolError("unexpected JMAP methodResponses")
        entry = responses[0]
        if not isinstance(entry, list) or len(entry) < 3:
            raise JmapProtocolError("malformed JMAP method response")

        name, data = entry[0], entry[1]
        if not isinstance(name, str) or not isinstance(data, Mapping):
            raise JmapProtocolError("malformed JMAP method response")
        if name == "error":
            error_type = str(data.get("type") or "unknown")
            description = data.get("description")
            raise JmapMethodError(
                error_type,
                description if isinstance(description, str) else None,
            )
        if name != method:
            raise JmapProtocolError(f"expected {method!r}, got {name!r}")
        return dict(data)


def _rewrite_session_origin(session: JmapSession, base_url: str) -> JmapSession:
    """Point session endpoints at the reachable base URL.

    Stalwart builds session URLs from its configured public hostname, which may
    not be reachable from the connector (local port mapping, reverse proxy, or
    tunnel). The path and query are preserved; only scheme and authority change.
    """
    return replace(
        session,
        api_url=_rewrite_url(session.api_url, base_url),
        download_url=_rewrite_url(session.download_url, base_url),
        event_source_url=(
            _rewrite_url(session.event_source_url, base_url)
            if session.event_source_url
            else None
        ),
    )


def _rewrite_url(url: str, base_url: str) -> str:
    base = urlsplit(base_url)
    target = urlsplit(url)
    if not base.scheme or not base.netloc or not target.scheme:
        return url
    return urlunsplit((base.scheme, base.netloc, target.path, target.query, ""))


def _download_url(session: JmapSession, blob_id: str) -> str:
    return (
        session.download_url.replace("{accountId}", quote(session.account_id, safe=""))
        .replace("{blobId}", quote(blob_id, safe=""))
        .replace("{name}", quote("message.eml", safe=""))
        .replace("{type}", quote("message/rfc822", safe=""))
    )


def _raise_for_status(response: httpx.Response) -> None:
    status = response.status_code
    if status < 400:
        return
    if status in (401, 403):
        raise JmapAuthError(f"JMAP authentication failed (HTTP {status})")
    if status == 429 or status >= 500:
        raise JmapConnectionError(
            f"JMAP server unavailable (HTTP {status})", retryable=True
        )
    raise JmapProtocolError(f"JMAP request rejected (HTTP {status})")
