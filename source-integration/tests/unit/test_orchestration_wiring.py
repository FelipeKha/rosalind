from __future__ import annotations

from rosalind_source_integration.orchestration.activities import (
    capture_pending,
    dispatch_outbox,
    sync_incremental,
    sync_initial,
)
from rosalind_source_integration.orchestration.workflows import SourceAccountWorkflow


def test_source_workflow_and_activities_import() -> None:
    assert SourceAccountWorkflow is not None
    for fn in (sync_initial, sync_incremental, capture_pending, dispatch_outbox):
        assert callable(fn)


def test_workflow_exposes_operator_signals() -> None:
    for name in ("pause", "resume", "stop"):
        assert hasattr(SourceAccountWorkflow, name)
