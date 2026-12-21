from __future__ import annotations

from types import SimpleNamespace

import pytest

from rag_eval.mcp.client import McpToolError, payload_from_result


def test_reads_structured_or_text_payload() -> None:
    structured = SimpleNamespace(
        is_error=False,
        structured_content={"results": []},
        content=[],
    )
    assert payload_from_result(structured) == {"results": []}

    text_payload = SimpleNamespace(
        is_error=False,
        structured_content=None,
        content=[SimpleNamespace(text='{"results": []}')],
    )
    assert payload_from_result(text_payload) == {"results": []}


def test_tool_error_is_not_treated_as_empty_results() -> None:
    result = SimpleNamespace(
        is_error=True,
        structured_content=None,
        content=[SimpleNamespace(text="insufficient_scope: email:search")],
    )
    with pytest.raises(McpToolError, match="insufficient_scope"):
        payload_from_result(result)
