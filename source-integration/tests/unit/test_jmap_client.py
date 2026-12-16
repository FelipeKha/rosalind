from __future__ import annotations

import json
from collections.abc import Callable

import httpx
import pytest

from rosalind_source_integration.adapters.outbound.jmap import (
    JmapAuthError,
    JmapClient,
    JmapMethodError,
)
from rosalind_source_integration.adapters.outbound.jmap.models import (
    CORE_CAPABILITY,
    MAIL_CAPABILITY,
)

SESSION = {
    "username": "alice@alice.rosalind.test",
    "apiUrl": "http://test/jmap/",
    "downloadUrl": "http://test/jmap/download/{accountId}/{blobId}/{name}?type={type}",
    "eventSourceUrl": "http://test/jmap/eventsource",
    "accounts": {
        "acc1": {
            "name": "alice@alice.rosalind.test",
            "accountCapabilities": {MAIL_CAPABILITY: {}},
        }
    },
    "primaryAccounts": {MAIL_CAPABILITY: "acc1"},
    "capabilities": {
        CORE_CAPABILITY: {"maxSizeRequest": 10_000_000, "maxObjectsInGet": 500},
        MAIL_CAPABILITY: {},
    },
}

EMAIL = {
    "id": "e1",
    "threadId": "t1",
    "blobId": "blob1",
    "mailboxIds": {"inbox": True},
    "keywords": {"$seen": True},
    "receivedAt": "2026-12-01T12:00:00Z",
    "size": 128,
    "hasAttachment": False,
    "subject": "not asserted",
    "from": [{"name": "Alice", "email": "alice@example.test"}],
}


def _client(handler: Callable[[httpx.Request], httpx.Response]) -> JmapClient:
    return JmapClient(
        base_url="http://test",
        username="alice",
        password="secret",
        transport=httpx.MockTransport(handler),
    )


def _api_handler(request: httpx.Request) -> httpx.Response:
    body = json.loads(request.content)
    method, arguments, _ = body["methodCalls"][0]

    payload: dict[str, object]
    if method == "Mailbox/get":
        payload = {
            "list": [
                {
                    "id": "m1",
                    "name": "Inbox",
                    "role": "inbox",
                    "totalEmails": 1,
                    "unreadEmails": 0,
                }
            ],
            "state": "ms1",
        }
    elif method == "Email/query":
        payload = {
            "ids": ["e1"],
            "position": arguments["position"],
            "total": 1,
            "queryState": "q1",
        }
    elif method == "Email/get" and arguments.get("ids") == []:
        payload = {"list": [], "notFound": [], "state": "es1"}
    elif method == "Email/get":
        payload = {"list": [EMAIL], "notFound": [], "state": "es1"}
    else:
        return httpx.Response(400, json={"error": "unexpected method"})

    return httpx.Response(
        200,
        json={"methodResponses": [[method, payload, "c0"]]},
    )


async def test_discover_and_read_paths() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/.well-known/jmap":
            return httpx.Response(200, json=SESSION)
        if request.url.path == "/jmap/":
            return _api_handler(request)
        if request.url.path == "/jmap/download/acc1/blob1/message.eml":
            return httpx.Response(200, content=b"From: a@example.test\r\n\r\nhello")
        return httpx.Response(404)

    client = _client(handler)
    try:
        capabilities = await client.discover()
        assert capabilities.account_id == "acc1"

        mailboxes = await client.get_mailboxes()
        assert [m.source_object_id for m in mailboxes] == ["m1"]

        state = await client.get_email_state()
        assert state == "es1"

        page = await client.list_emails(position=0, limit=10)
        assert page.source_ids == ("e1",)

        emails = await client.get_emails(page.source_ids)
        assert emails[0].source_object_id == "e1"
        assert emails[0].blob_id == "blob1"
        assert emails[0].mailbox_ids == frozenset({"inbox"})

        chunks = [
            chunk
            async for chunk in client.download_raw_message(
                source_email_id="e1", blob_id="blob1"
            )
        ]
        assert b"".join(chunks).startswith(b"From:")
    finally:
        await client.aclose()


async def test_session_urls_are_rewritten_to_reachable_origin() -> None:
    advertised = {
        **SESSION,
        "apiUrl": "https://mail.internal.test/jmap/",
        "downloadUrl": (
            "https://mail.internal.test/jmap/download/{accountId}/{blobId}/{name}"
            "?accept={type}"
        ),
        "eventSourceUrl": "https://mail.internal.test/jmap/eventsource/",
    }

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/.well-known/jmap":
            return httpx.Response(200, json=advertised)
        return httpx.Response(404)

    client = JmapClient(
        base_url="http://127.0.0.1:8180",
        username="alice",
        password="secret",
        transport=httpx.MockTransport(handler),
    )
    try:
        capabilities = await client.discover()
        assert capabilities.api_url == "http://127.0.0.1:8180/jmap/"
        assert capabilities.download_url.startswith(
            "http://127.0.0.1:8180/jmap/download/"
        )
        assert capabilities.event_source_url == (
            "http://127.0.0.1:8180/jmap/eventsource/"
        )
    finally:
        await client.aclose()


async def test_method_error_is_raised() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/.well-known/jmap":
            return httpx.Response(200, json=SESSION)
        return httpx.Response(
            200,
            json={
                "methodResponses": [
                    ["error", {"type": "serverFail", "description": "boom"}, "c0"]
                ]
            },
        )

    client = _client(handler)
    try:
        with pytest.raises(JmapMethodError) as excinfo:
            await client.get_mailboxes()
        assert excinfo.value.error_type == "serverFail"
        assert excinfo.value.retryable is True
    finally:
        await client.aclose()


async def test_auth_failure_is_not_retryable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401)

    client = _client(handler)
    try:
        with pytest.raises(JmapAuthError):
            await client.discover()
    finally:
        await client.aclose()


async def test_mtls_uses_explicit_ssl_context(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeContext:
        def __init__(self) -> None:
            self.cert_chain: tuple[str, str] | None = None

        def load_cert_chain(self, *, certfile: str, keyfile: str) -> None:
            self.cert_chain = (certfile, keyfile)

    context = FakeContext()
    monkeypatch.setattr(
        "rosalind_source_integration.adapters.outbound.jmap.client.ssl."
        "create_default_context",
        lambda cafile=None: context,
    )
    client = JmapClient(
        base_url="https://jmap-gateway:8089",
        username="alice",
        password="secret",
        ca_bundle="/ca.pem",
        client_cert="/client.pem",
        client_key="/client-key.pem",
        transport=httpx.MockTransport(lambda request: httpx.Response(200)),
    )
    try:
        assert context.cert_chain == ("/client.pem", "/client-key.pem")
        assert client is not None
    finally:
        await client.aclose()
