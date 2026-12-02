from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest

from rosalind_retrieval.application.cursor import Cursor, CursorError, decode, encode
from rosalind_retrieval.domain.search import InvalidSearchRequest

FINGERPRINT = "a" * 64


def test_ranked_cursor_round_trip() -> None:
    cursor = Cursor(kind="ranked", fingerprint=FINGERPRINT, offset=20)
    decoded = decode(encode(cursor), fingerprint=FINGERPRINT, kind="ranked")
    assert decoded == cursor


def test_list_cursor_round_trip() -> None:
    cursor = Cursor(
        kind="list",
        fingerprint=FINGERPRINT,
        sent_at=datetime(2026, 1, 2, tzinfo=UTC),
        resource_id=uuid.uuid4(),
    )
    decoded = decode(encode(cursor), fingerprint=FINGERPRINT, kind="list")
    assert decoded == cursor


def test_cursor_is_bound_to_the_fingerprint() -> None:
    token = encode(Cursor(kind="ranked", fingerprint=FINGERPRINT, offset=5))
    with pytest.raises(InvalidSearchRequest):
        decode(token, fingerprint="b" * 64, kind="ranked")


def test_malformed_cursor_is_rejected() -> None:
    with pytest.raises(CursorError):
        decode("not-a-cursor", fingerprint=FINGERPRINT, kind="ranked")
