from __future__ import annotations

from rosalind_content_processing.orchestration.activities import (
    dispatch_content_outbox,
    process_email_content,
    purge_email_content,
)
from rosalind_content_processing.orchestration.workflows import (
    DeleteEmailContentWorkflow,
    ProcessEmailWorkflow,
)


def test_workflows_and_activities_import() -> None:
    assert ProcessEmailWorkflow is not None
    assert DeleteEmailContentWorkflow is not None
    for fn in (process_email_content, purge_email_content, dispatch_content_outbox):
        assert callable(fn)
