from __future__ import annotations

import uuid

import pytest

from rosalind_contracts import (
    ContractError,
    EnvironmentRef,
    SourceEmailRef,
    missing_environment_columns,
    missing_source_email_columns,
    verify_environment_columns,
    verify_source_email_columns,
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
