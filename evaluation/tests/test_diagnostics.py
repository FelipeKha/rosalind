from __future__ import annotations

from rag_eval.diagnostics import DIAGNOSTIC_SQL, normalize_state


def _row(**overrides: object) -> dict[str, object]:
    row: dict[str, object] = {
        "resource_id": "resource-1",
        "source_generation": 2,
        "source_status": "active",
        "raw_capture_status": "captured",
        "extraction_ready": True,
        "extraction_failed": False,
        "extraction_error": None,
        "index_availability": "active",
        "index_generation": 2,
        "indexing_failed": False,
        "indexing_error": None,
    }
    row.update(overrides)
    return row


def test_normalizes_ingestion_readiness_without_content() -> None:
    assert normalize_state("m1", None).state == "missing"
    assert normalize_state("m1", _row(raw_capture_status="failed")).state == "failed"
    assert normalize_state("m1", _row(raw_capture_status="pending")).state == "pending"
    assert (
        normalize_state(
            "m1",
            _row(extraction_ready=False, extraction_failed=True),
        ).state
        == "failed"
    )
    assert normalize_state("m1", _row(extraction_ready=False)).state == "pending"
    assert normalize_state("m1", _row(index_generation=1)).state == "pending"
    assert normalize_state("m1", _row()).state == "ready"
    assert normalize_state("m1", _row(source_status="deleted")).state == "deleted"


def test_diagnostic_query_does_not_select_message_content() -> None:
    lowered = DIAGNOSTIC_SQL.lower()
    for forbidden in (
        "subject",
        "body",
        "sender",
        "recipient",
        "participants",
        "raw_text",
        "normalised_text",
        "original_html",
        "raw_object_key",
    ):
        assert forbidden not in lowered
