"""Translate JMAP JSON into source-neutral domain value objects.

This is the only module that knows JMAP's wire shape. It performs no I/O and
makes no persistence decisions.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from rosalind_source_integration.adapters.outbound.jmap.errors import (
    JmapCapabilityError,
    JmapProtocolError,
)
from rosalind_source_integration.domain import (
    EmailPage,
    SourceAddress,
    SourceCapabilities,
    SourceChangePage,
    SourceEmail,
    SourceMailbox,
)

CORE_CAPABILITY = "urn:ietf:params:jmap:core"
MAIL_CAPABILITY = "urn:ietf:params:jmap:mail"

REQUIRED_CAPABILITIES = frozenset({CORE_CAPABILITY, MAIL_CAPABILITY})


@dataclass(frozen=True)
class JmapSession:
    username: str | None
    account_id: str
    api_url: str
    download_url: str
    event_source_url: str | None
    capabilities: frozenset[str]
    max_size_request: int | None
    max_objects_in_get: int | None

    def to_capabilities(self) -> SourceCapabilities:
        return SourceCapabilities(
            username=self.username,
            account_id=self.account_id,
            api_url=self.api_url,
            download_url=self.download_url,
            event_source_url=self.event_source_url,
            capabilities=self.capabilities,
            max_size_request=self.max_size_request,
            max_objects_in_get=self.max_objects_in_get,
        )


def parse_session(payload: Mapping[str, Any]) -> JmapSession:
    """Validate a JMAP session resource and resolve the mail account id."""
    capabilities_raw = payload.get("capabilities")
    if not isinstance(capabilities_raw, Mapping):
        raise JmapProtocolError("session is missing capabilities")
    capabilities = frozenset(str(name) for name in capabilities_raw)

    missing = REQUIRED_CAPABILITIES - capabilities
    if missing:
        raise JmapCapabilityError(
            "session is missing required capabilities: " + ", ".join(sorted(missing))
        )

    api_url = _require_str(payload, "apiUrl")
    download_url = _require_str(payload, "downloadUrl")
    account_id = _resolve_account_id(payload)

    core = capabilities_raw.get(CORE_CAPABILITY)
    core_map = core if isinstance(core, Mapping) else {}

    return JmapSession(
        username=_optional_str(payload.get("username")),
        account_id=account_id,
        api_url=api_url,
        download_url=download_url,
        event_source_url=_optional_str(payload.get("eventSourceUrl")),
        capabilities=capabilities,
        max_size_request=_optional_int(core_map.get("maxSizeRequest")),
        max_objects_in_get=_optional_int(core_map.get("maxObjectsInGet")),
    )


def _resolve_account_id(payload: Mapping[str, Any]) -> str:
    primary = payload.get("primaryAccounts")
    if isinstance(primary, Mapping):
        candidate = primary.get(MAIL_CAPABILITY)
        if isinstance(candidate, str) and candidate:
            return candidate

    accounts = payload.get("accounts")
    if isinstance(accounts, Mapping):
        for account_id, account in accounts.items():
            if not isinstance(account, Mapping):
                continue
            account_capabilities = account.get("accountCapabilities")
            if isinstance(account_capabilities, Mapping) and (
                MAIL_CAPABILITY in account_capabilities
            ):
                return str(account_id)

    raise JmapCapabilityError("no account exposes the JMAP mail capability")


def parse_mailbox(payload: Mapping[str, Any]) -> SourceMailbox:
    return SourceMailbox(
        source_object_id=_require_str(payload, "id"),
        name=_require_str(payload, "name"),
        parent_source_id=_optional_str(payload.get("parentId")),
        role=_optional_str(payload.get("role")),
        sort_order=_optional_int(payload.get("sortOrder")) or 0,
        total_emails=_optional_int(payload.get("totalEmails")),
        unread_emails=_optional_int(payload.get("unreadEmails")),
    )


def parse_email(payload: Mapping[str, Any]) -> SourceEmail:
    return SourceEmail(
        source_object_id=_require_str(payload, "id"),
        source_thread_id=_optional_str(payload.get("threadId")),
        blob_id=_optional_str(payload.get("blobId")),
        rfc_message_id=_first_string(payload.get("messageId")),
        mailbox_ids=_true_keys(payload.get("mailboxIds")),
        keywords=_bool_map(payload.get("keywords")),
        received_at=_parse_datetime(payload.get("receivedAt")),
        sent_at=_parse_datetime(payload.get("sentAt")),
        size=_optional_int(payload.get("size")),
        has_attachment=bool(payload.get("hasAttachment", False)),
        subject=_optional_str(payload.get("subject")),
        sender=_parse_addresses(payload.get("sender")),
        from_=_parse_addresses(payload.get("from")),
        to=_parse_addresses(payload.get("to")),
        cc=_parse_addresses(payload.get("cc")),
        bcc=_parse_addresses(payload.get("bcc")),
        reply_to=_parse_addresses(payload.get("replyTo")),
        in_reply_to=_string_tuple(payload.get("inReplyTo")),
        references=_string_tuple(payload.get("references")),
        preview=_optional_str(payload.get("preview")),
    )


def parse_query(payload: Mapping[str, Any]) -> EmailPage:
    return EmailPage(
        source_ids=_string_tuple(payload.get("ids")),
        position=_optional_int(payload.get("position")) or 0,
        total=_optional_int(payload.get("total")),
        query_state=_optional_str(payload.get("queryState")),
    )


def parse_changes(payload: Mapping[str, Any], object_type: str) -> SourceChangePage:
    return SourceChangePage(
        object_type=object_type,
        created=_string_tuple(payload.get("created")),
        updated=_string_tuple(payload.get("updated")),
        destroyed=_string_tuple(payload.get("destroyed")),
        old_state=_require_str(payload, "oldState"),
        new_state=_require_str(payload, "newState"),
        has_more_changes=bool(payload.get("hasMoreChanges", False)),
    )


def _require_str(payload: Mapping[str, Any], key: str) -> str:
    value = payload.get(key)
    if not isinstance(value, str) or not value:
        raise JmapProtocolError(f"missing or invalid {key!r}")
    return value


def _optional_str(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def _optional_int(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    return None


def _string_tuple(value: object) -> tuple[str, ...]:
    if not isinstance(value, list):
        return ()
    return tuple(item for item in value if isinstance(item, str) and item)


def _first_string(value: object) -> str | None:
    for item in _string_tuple(value):
        return item
    return None


def _true_keys(value: object) -> frozenset[str]:
    if not isinstance(value, Mapping):
        return frozenset()
    return frozenset(str(key) for key, enabled in value.items() if enabled)


def _bool_map(value: object) -> dict[str, bool]:
    if not isinstance(value, Mapping):
        return {}
    return {str(key): bool(enabled) for key, enabled in value.items()}


def _parse_addresses(value: object) -> tuple[SourceAddress, ...]:
    if not isinstance(value, list):
        return ()
    addresses: list[SourceAddress] = []
    for item in value:
        if not isinstance(item, Mapping):
            continue
        email = item.get("email")
        if not isinstance(email, str) or not email:
            continue
        name = item.get("name")
        addresses.append(
            SourceAddress(
                name=name if isinstance(name, str) and name else None,
                email=email,
            )
        )
    return tuple(addresses)


def _parse_datetime(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    normalized = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed
