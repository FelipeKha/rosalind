from __future__ import annotations

from rosalind_content_processing.adapters.outbound.persistence import (
    Attachment,
    ContentOutboxEvent,
    ExtractedContent,
    ExtractionError,
    ExtractionRun,
    ProcessingProfile,
    PurgeState,
)


def test_models_live_in_content_schema() -> None:
    for model in (
        ProcessingProfile,
        ExtractionRun,
        Attachment,
        ExtractedContent,
        ExtractionError,
        ContentOutboxEvent,
        PurgeState,
    ):
        assert model.__table__.schema == "content"


def test_table_names() -> None:
    assert ExtractionRun.__tablename__ == "extraction_runs"
    assert ExtractedContent.__tablename__ == "extracted_contents"
    assert Attachment.__tablename__ == "attachments"
    assert ContentOutboxEvent.__tablename__ == "outbox_events"
    assert PurgeState.__tablename__ == "purge_state"


def test_no_cross_service_foreign_keys() -> None:
    for model in (ExtractionRun, ExtractedContent, Attachment):
        for foreign_key in model.__table__.foreign_keys:
            assert foreign_key.column.table.schema == "content"
