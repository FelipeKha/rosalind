from __future__ import annotations

import pytest

from rosalind_source_integration.adapters.outbound.jmap.errors import (
    JmapCapabilityError,
)
from rosalind_source_integration.adapters.outbound.jmap.models import (
    CORE_CAPABILITY,
    MAIL_CAPABILITY,
    parse_changes,
    parse_email,
    parse_mailbox,
    parse_query,
    parse_session,
)


def _session_payload() -> dict[str, object]:
    return {
        "username": "alice@alice.rosalind.test",
        "apiUrl": "http://127.0.0.1:8180/jmap/",
        "downloadUrl": (
            "http://127.0.0.1:8180/jmap/download/{accountId}/{blobId}/{name}"
            "?type={type}"
        ),
        "eventSourceUrl": "http://127.0.0.1:8180/jmap/eventsource",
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


def test_parse_session_resolves_account_and_capabilities() -> None:
    session = parse_session(_session_payload())

    assert session.account_id == "acc1"
    assert session.api_url == "http://127.0.0.1:8180/jmap/"
    assert session.event_source_url == "http://127.0.0.1:8180/jmap/eventsource"
    assert CORE_CAPABILITY in session.capabilities
    assert MAIL_CAPABILITY in session.capabilities
    assert session.max_objects_in_get == 500


def test_parse_session_rejects_missing_mail_capability() -> None:
    payload = _session_payload()
    payload["capabilities"] = {CORE_CAPABILITY: {}}
    payload["accounts"] = {"acc1": {"accountCapabilities": {}}}

    with pytest.raises(JmapCapabilityError):
        parse_session(payload)


def test_parse_email_normalises_envelope() -> None:
    email = parse_email(
        {
            "id": "e1",
            "threadId": "t1",
            "blobId": "b1",
            "messageId": ["<root@example.test>"],
            "mailboxIds": {"inbox": True, "archive": False},
            "keywords": {"$seen": True, "$flagged": False},
            "receivedAt": "2026-12-01T12:00:00Z",
            "size": 2048,
            "hasAttachment": True,
            "subject": "ignored in assertions",
            "from": [{"name": "Alice", "email": "alice@example.test"}],
            "to": [{"name": None, "email": "bob@example.test"}],
            "inReplyTo": ["<parent@example.test>"],
            "references": ["<root@example.test>"],
        }
    )

    assert email.source_object_id == "e1"
    assert email.source_thread_id == "t1"
    assert email.blob_id == "b1"
    assert email.rfc_message_id == "<root@example.test>"
    assert email.mailbox_ids == frozenset({"inbox"})
    assert email.keywords == {"$seen": True, "$flagged": False}
    assert email.received_at is not None
    assert email.received_at.tzinfo is not None
    assert email.from_[0].email == "alice@example.test"
    assert email.to[0].email == "bob@example.test"
    assert email.in_reply_to == ("<parent@example.test>",)


def test_parse_mailbox() -> None:
    mailbox = parse_mailbox(
        {
            "id": "m1",
            "name": "Inbox",
            "parentId": None,
            "role": "inbox",
            "sortOrder": 1,
            "totalEmails": 12,
            "unreadEmails": 3,
        }
    )

    assert mailbox.source_object_id == "m1"
    assert mailbox.role == "inbox"
    assert mailbox.total_emails == 12


def test_parse_query_and_changes() -> None:
    page = parse_query(
        {"ids": ["e1", "e2"], "position": 0, "total": 2, "queryState": "q1"}
    )
    changes = parse_changes(
        {
            "oldState": "s1",
            "newState": "s2",
            "hasMoreChanges": True,
            "created": ["e3"],
            "destroyed": ["e4"],
        },
        "Email",
    )

    assert page.source_ids == ("e1", "e2")
    assert page.total == 2
    assert changes.old_state == "s1"
    assert changes.new_state == "s2"
    assert changes.has_more_changes is True
    assert changes.created == ("e3",)
    assert changes.updated == ()
    assert changes.destroyed == ("e4",)
