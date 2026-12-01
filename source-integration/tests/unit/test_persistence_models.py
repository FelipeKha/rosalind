from __future__ import annotations

from rosalind_source_integration.adapters.outbound.persistence import (
    DeletionTombstone,
    Email,
    EmailMailbox,
    Mailbox,
    OutboxEvent,
    SourceAccount,
    SourceSyncState,
)


def test_models_live_in_source_schema() -> None:
    for model in (
        SourceAccount,
        SourceSyncState,
        Mailbox,
        Email,
        EmailMailbox,
        DeletionTombstone,
        OutboxEvent,
    ):
        assert model.__table__.schema == "source"


def test_table_names() -> None:
    assert SourceAccount.__tablename__ == "source_accounts"
    assert SourceSyncState.__tablename__ == "source_sync_states"
    assert Email.__tablename__ == "emails"
    assert EmailMailbox.__tablename__ == "email_mailboxes"
    assert DeletionTombstone.__tablename__ == "deletion_tombstones"
    assert OutboxEvent.__tablename__ == "outbox_events"


def test_no_parsed_content_columns() -> None:
    columns = set(Email.__table__.columns.keys())
    assert "raw_object_key" in columns
    assert "normalised_text" not in columns
    assert "extracted_text" not in columns
