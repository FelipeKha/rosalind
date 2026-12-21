"""Minimal JMAP client for RFC 8620 blob upload and Email/import."""

from __future__ import annotations

import base64
from dataclasses import dataclass
from typing import Any

import httpx


class JmapError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class JmapSettings:
    session_url: str
    mailbox: str
    username: str | None = None
    password: str | None = None
    bearer_token: str | None = None
    account_id: str | None = None


class JmapClient:
    def __init__(
        self,
        settings: JmapSettings,
        *,
        transport: httpx.BaseTransport | None = None,
        timeout: float = 30.0,
    ) -> None:
        headers = {"Accept": "application/json"}
        if settings.bearer_token:
            headers["Authorization"] = f"Bearer {settings.bearer_token}"
        elif settings.username and settings.password:
            credentials = f"{settings.username}:{settings.password}".encode()
            headers["Authorization"] = "Basic " + base64.b64encode(credentials).decode(
                "ascii"
            )
        elif settings.username:
            raise ValueError("a Stalwart password or bearer token is required")
        else:
            raise ValueError("Stalwart authentication is not configured")
        self._client = httpx.Client(
            headers=headers,
            timeout=timeout,
            follow_redirects=True,
            transport=transport,
        )
        self._settings = settings
        self._session: dict[str, Any] | None = None

    def __enter__(self) -> JmapClient:
        return self

    def __exit__(self, *_: object) -> None:
        self._client.close()

    def _request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        try:
            response = self._client.request(method, url, **kwargs)
        except httpx.HTTPError as exc:
            raise JmapError(f"JMAP {method} failed: {type(exc).__name__}") from exc
        if response.status_code >= 400:
            raise JmapError(f"JMAP {method} returned HTTP {response.status_code}")
        return response

    def session(self) -> dict[str, Any]:
        if self._session is None:
            self._session = self._request("GET", self._settings.session_url).json()
        return self._session

    @property
    def account_id(self) -> str:
        if self._settings.account_id:
            return self._settings.account_id
        accounts = self.session().get("primaryAccounts", {})
        account = accounts.get("urn:ietf:params:jmap:mail")
        if not isinstance(account, str) or not account:
            raise JmapError("JMAP session has no primary mail account")
        return account

    def _api(self, calls: list[list[Any]]) -> list[dict[str, Any]]:
        url = self.session().get("apiUrl")
        if not isinstance(url, str):
            raise JmapError("JMAP session has no apiUrl")
        response = self._request(
            "POST",
            url,
            json={
                "using": [
                    "urn:ietf:params:jmap:core",
                    "urn:ietf:params:jmap:mail",
                ],
                "methodCalls": calls,
            },
        )
        payload = response.json()
        responses = payload.get("methodResponses")
        if not isinstance(responses, list):
            raise JmapError("JMAP response has no methodResponses")
        results: list[dict[str, Any]] = []
        for item in responses:
            if not isinstance(item, list) or len(item) < 3:
                raise JmapError("JMAP response contained a malformed method response")
            if item[0] == "error":
                arguments = item[2] if isinstance(item[2], dict) else {}
                raise JmapError(f"JMAP method failed: {arguments.get('type', 'error')}")
            results.append({"method": item[0], "arguments": item[1]})
        return results

    def mailbox_id(self) -> str:
        results = self._api(
            [
                [
                    "Mailbox/get",
                    {
                        "accountId": self.account_id,
                        "ids": None,
                        "properties": ["id", "name", "role"],
                    },
                    "c0",
                ]
            ]
        )
        arguments = results[0]["arguments"]
        for mailbox in arguments.get("list", []):
            if mailbox.get("name") == self._settings.mailbox:
                identifier = mailbox.get("id")
                if isinstance(identifier, str):
                    return identifier
        raise JmapError(f"mailbox {self._settings.mailbox!r} was not found")

    def find_by_keyword(self, mailbox_id: str, keyword: str) -> str | None:
        results = self._api(
            [
                [
                    "Email/query",
                    {
                        "accountId": self.account_id,
                        "filter": {
                            "inMailbox": mailbox_id,
                            "hasKeyword": keyword,
                        },
                        "limit": 1,
                    },
                    "c0",
                ]
            ]
        )
        ids = results[0]["arguments"].get("ids", [])
        if ids and isinstance(ids[0], str):
            return ids[0]
        return None

    def import_message(self, mailbox_id: str, keyword: str, raw_message: bytes) -> str:
        upload_url = self.session().get("uploadUrl")
        if not isinstance(upload_url, str):
            raise JmapError("JMAP session has no uploadUrl")
        url = upload_url.replace("{accountId}", self.account_id)
        upload = self._request(
            "POST",
            url,
            content=raw_message,
            headers={"Content-Type": "message/rfc822"},
        ).json()
        blob_id = upload.get("blobId")
        if not isinstance(blob_id, str):
            raise JmapError("JMAP blob upload returned no blobId")

        results = self._api(
            [
                [
                    "Email/import",
                    {
                        "accountId": self.account_id,
                        "emails": {
                            "seed": {
                                "blobId": blob_id,
                                "mailboxIds": {mailbox_id: True},
                                "keywords": {keyword: True},
                            }
                        },
                    },
                    "c0",
                ]
            ]
        )
        arguments = results[0]["arguments"]
        imported = arguments.get("imported")
        if not isinstance(imported, dict) or "seed" not in imported:
            not_created = arguments.get("notCreated", {})
            reason = "import was not created"
            if isinstance(not_created, dict) and isinstance(
                not_created.get("seed"), dict
            ):
                reason = str(not_created["seed"].get("type", reason))
            raise JmapError(f"JMAP Email/import failed: {reason}")
        email_id = imported["seed"].get("id")
        if not isinstance(email_id, str):
            raise JmapError("JMAP Email/import returned no email id")
        return email_id
