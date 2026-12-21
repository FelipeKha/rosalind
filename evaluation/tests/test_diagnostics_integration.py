from __future__ import annotations

import os

import pytest

from rag_eval.diagnostics import DiagnosticClient, DiagnosticSettings


@pytest.mark.skipif(
    not os.environ.get("RAG_EVAL_TEST_DATABASE_URL"),
    reason="requires a migrated isolated data-environment database",
)
def test_diagnostic_query_runs_against_migrated_schema() -> None:
    client = DiagnosticClient(
        DiagnosticSettings(
            database_url=os.environ["RAG_EVAL_TEST_DATABASE_URL"],
            source_account_id=os.environ.get(
                "RAG_EVAL_TEST_SOURCE_ACCOUNT_ID",
                "00000000-0000-0000-0000-000000000000",
            ),
        )
    )
    result = client.lookup(["definitely-not-a-message"])
    assert result["definitely-not-a-message"].state == "missing"
