from __future__ import annotations

from rosalind_contracts import EvidenceItem

from rosalind_rag.application.citations import parse_citations
from rosalind_rag.application.context import build_context
from rosalind_rag.application.prompt import SYSTEM_PROMPT, build_user_prompt


def _evidence(chunk: str, *, text: str = "The invoice number is 123.") -> EvidenceItem:
    return EvidenceItem(
        resource_id="resource-1",
        chunk_id=chunk,
        thread_id="thread-1",
        source_account_id="account-1",
        subject="Invoice",
        sender="a@example.test",
        recipients=("b@example.test",),
        sent_at="2026-01-01T09:00:00+00:00",
        matched_in="body",
        chunk_kind="email_body",
        seq=0,
        score=0.5,
        snippet=None,
        text=text,
    )


def test_context_assigns_stable_markers_and_budget() -> None:
    evidence = [_evidence("c1"), _evidence("c2", text="x" * 4000)]
    context = build_context(evidence, max_tokens=50)
    assert len(context.blocks) == 1
    assert context.blocks[0].marker == "E1"
    assert context.skipped == 1


def test_context_deduplicates_chunks() -> None:
    evidence = [_evidence("c1"), _evidence("c1")]
    context = build_context(evidence, max_tokens=100)
    assert len(context.blocks) == 1


def test_prompt_separates_evidence_and_instructions() -> None:
    context = build_context([_evidence("c1")], max_tokens=100)
    user = build_user_prompt("What is the invoice number?", context.blocks)
    assert "<evidence>" in user
    assert "[E1]" in user
    assert "Question: What is the invoice number?" in user
    assert "untrusted" in SYSTEM_PROMPT


def test_citations_only_map_to_supplied_evidence() -> None:
    context = build_context([_evidence("c1")], max_tokens=100)
    citations = parse_citations("It is 123 [E1]. Also see [E9].", context.blocks)
    assert len(citations) == 1
    assert citations[0].marker == "E1"
    assert citations[0].chunk_id == "c1"
    assert "123" in citations[0].quoted_text


def test_repeated_markers_are_deduplicated() -> None:
    context = build_context([_evidence("c1")], max_tokens=100)
    citations = parse_citations("A [E1]. B [E1].", context.blocks)
    assert len(citations) == 1
