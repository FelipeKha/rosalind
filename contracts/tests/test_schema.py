from __future__ import annotations

import uuid

import pytest

from rosalind_contracts import (
    AttachmentRef,
    ContractError,
    EnvironmentRef,
    IndexableContentRef,
    IndexingSourceEmailRef,
    SourceEmailRef,
    missing_attachment_columns,
    missing_environment_columns,
    missing_extracted_content_columns,
    missing_indexing_source_email_columns,
    missing_source_email_columns,
    verify_attachment_columns,
    verify_environment_columns,
    verify_extracted_content_columns,
    verify_indexing_source_email_columns,
    verify_source_email_columns,
)
from rosalind_contracts.schema import (
    INDEXING_ATTACHMENT_COLUMNS,
    INDEXING_EXTRACTED_CONTENT_COLUMNS,
    INDEXING_SOURCE_EMAIL_COLUMNS,
)

ACCOUNT = uuid.UUID("22222222-2222-2222-2222-222222222222")
RESOURCE = uuid.UUID("33333333-3333-3333-3333-333333333333")


def _email_row(**overrides: object) -> dict[str, object]:
    row: dict[str, object] = {
        "id": str(RESOURCE),
        "source_account_id": str(ACCOUNT),
        "source_email_id": "e1",
        "source_generation": 3,
        "source_status": "active",
        "raw_object_key": "env/raw/e1.eml",
        "raw_sha256": "sha256:abc",
        "raw_capture_status": "captured",
        "source_fingerprint": "fp",
        "subject": "irrelevant",
    }
    row.update(overrides)
    return row


def test_source_email_ref_from_row() -> None:
    ref = SourceEmailRef.from_row(_email_row())
    assert ref.id == RESOURCE
    assert ref.source_generation == 3
    assert ref.is_processable is True


@pytest.mark.parametrize(
    ("overrides", "processable"),
    [
        ({"source_status": "trashed"}, True),
        ({"source_status": "deleted"}, False),
        ({"source_status": "source_unavailable"}, False),
        ({"raw_capture_status": "pending"}, False),
        ({"raw_object_key": None}, False),
    ],
)
def test_source_email_ref_processability(
    overrides: dict[str, object], processable: bool
) -> None:
    ref = SourceEmailRef.from_row(_email_row(**overrides))
    assert ref.is_processable is processable


def test_missing_columns_detected() -> None:
    columns = ("id", "source_account_id")
    missing = missing_source_email_columns(columns)
    assert "source_generation" in missing
    assert "id" not in missing
    with pytest.raises(ContractError):
        verify_source_email_columns(columns)


def test_environment_ref_and_columns() -> None:
    row = {
        "environment_id": str(uuid.uuid4()),
        "user_id": None,
        "deployment_type": "local",
        "postgres_cluster_id": "cluster-a",
        "database_name": "rosalind_env_abc",
        "region": None,
        "credentials_secret_ref": "secret/env",
        "status": "active",
    }
    ref = EnvironmentRef.from_row(row)
    assert ref.status == "active"
    assert ref.user_id is None

    assert missing_environment_columns(row.keys()) == ()
    verify_environment_columns(row.keys())


def _indexing_email_row(**overrides: object) -> dict[str, object]:
    row: dict[str, object] = {
        "id": str(RESOURCE),
        "source_account_id": str(ACCOUNT),
        "source_email_id": "e1",
        "source_generation": 3,
        "source_status": "active",
        "subject": "Quarterly plan",
        "sent_at": None,
        "received_at": None,
        "has_attachment": False,
        "participants": [
            {"role": "from", "name": "Alex", "address": "alex@example.test", "seq": 0},
            {"role": "to", "name": None, "address": "me@example.test", "seq": 0},
        ],
        "keywords": {"$seen": True},
    }
    row.update(overrides)
    return row


def test_indexing_source_email_ref() -> None:
    ref = IndexingSourceEmailRef.from_row(_indexing_email_row())
    assert ref.id == RESOURCE
    assert ref.is_indexable is True
    assert ref.senders()[0].address == "alex@example.test"
    assert ref.senders()[0].display == "Alex <alex@example.test>"
    assert ref.recipients()[0].address == "me@example.test"
    assert ref.keywords == {"$seen": True}


def test_indexing_source_email_deleted_not_indexable() -> None:
    ref = IndexingSourceEmailRef.from_row(_indexing_email_row(source_status="deleted"))
    assert ref.is_indexable is False


def test_indexable_content_ref() -> None:
    content_id = uuid.uuid4()
    ref = IndexableContentRef.from_row(
        {
            "id": str(content_id),
            "resource_id": str(RESOURCE),
            "source_generation": 3,
            "content_kind": "email_body",
            "attachment_id": None,
            "extracted_content_hash": "sha256:abc",
            "normalised_text": "hello",
            "is_active": True,
        }
    )
    assert ref.id == content_id
    assert ref.attachment_id is None
    assert ref.normalised_text == "hello"


def test_attachment_ref() -> None:
    attachment_id = uuid.uuid4()
    ref = AttachmentRef.from_row(
        {
            "id": str(attachment_id),
            "resource_id": str(RESOURCE),
            "source_generation": 3,
            "filename": "report.pdf",
            "detected_mime": "application/pdf",
            "page_count": 4,
            "truncated": False,
        }
    )
    assert ref.id == attachment_id
    assert ref.filename == "report.pdf"
    assert ref.page_count == 4


def test_indexing_column_contracts() -> None:
    assert missing_indexing_source_email_columns(INDEXING_SOURCE_EMAIL_COLUMNS) == ()
    assert missing_extracted_content_columns(INDEXING_EXTRACTED_CONTENT_COLUMNS) == ()
    assert missing_attachment_columns(INDEXING_ATTACHMENT_COLUMNS) == ()
    verify_indexing_source_email_columns(INDEXING_SOURCE_EMAIL_COLUMNS)
    verify_extracted_content_columns(INDEXING_EXTRACTED_CONTENT_COLUMNS)
    verify_attachment_columns(INDEXING_ATTACHMENT_COLUMNS)

    with pytest.raises(ContractError):
        verify_extracted_content_columns(("id",))
    with pytest.raises(ContractError):
        verify_attachment_columns(("id",))
