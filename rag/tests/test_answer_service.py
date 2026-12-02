from __future__ import annotations

from dataclasses import dataclass

from rosalind_contracts import (
    EvidenceItem,
    RetrievalRequest,
    RetrievalResponse,
)

from rosalind_rag.application.answer import AnswerConfig, AnswerService
from rosalind_rag.application.ports import LLMResult
from rosalind_rag.domain.answer import AnswerRequest


def _evidence() -> EvidenceItem:
    return EvidenceItem(
        resource_id="resource-1",
        chunk_id="chunk-1",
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
        text="The invoice number is 123.",
    )


def _response(results: tuple[EvidenceItem, ...]) -> RetrievalResponse:
    return RetrievalResponse(
        request_id="11111111-1111-1111-1111-111111111111",
        environment_id="22222222-2222-2222-2222-222222222222",
        mode_effective="hybrid",
        results=results,
        applied_filters={},
    )


@dataclass
class FakeRetrieval:
    response: RetrievalResponse
    calls: int = 0

    def search(self, token: str, request: RetrievalRequest) -> RetrievalResponse:
        self.calls += 1
        return self.response


@dataclass
class FakeLLM:
    text: str
    calls: int = 0

    def generate(self, *, system: str, user: str) -> LLMResult:
        self.calls += 1
        return LLMResult(text=self.text, model="fake-model")


def _service(retrieval: FakeRetrieval, llm: FakeLLM) -> AnswerService:
    return AnswerService(
        config=AnswerConfig(
            max_context_tokens=6000, max_limit=25, max_query_chars=2000
        ),
        retrieval=retrieval,
        llm=llm,
    )


def test_answer_returns_validated_citations() -> None:
    retrieval = FakeRetrieval(_response((_evidence(),)))
    llm = FakeLLM("The invoice number is 123 [E1].")

    result = _service(retrieval, llm).answer("token", AnswerRequest(query="invoice?"))

    assert result.insufficient_evidence is False
    assert result.answer.startswith("The invoice number")
    assert [c.marker for c in result.citations] == ["E1"]
    assert result.citations[0].chunk_id == "chunk-1"


def test_abstains_when_model_reports_insufficient_evidence() -> None:
    retrieval = FakeRetrieval(_response((_evidence(),)))
    llm = FakeLLM("INSUFFICIENT_EVIDENCE")

    result = _service(retrieval, llm).answer("token", AnswerRequest(query="invoice?"))

    assert result.insufficient_evidence is True
    assert result.citations == ()


def test_abstains_without_calling_model_when_nothing_is_retrieved() -> None:
    retrieval = FakeRetrieval(_response(()))
    llm = FakeLLM("should not be called")

    result = _service(retrieval, llm).answer("token", AnswerRequest(query="invoice?"))

    assert result.insufficient_evidence is True
    assert llm.calls == 0


def test_invented_citation_is_dropped() -> None:
    retrieval = FakeRetrieval(_response((_evidence(),)))
    llm = FakeLLM("The invoice is 123 [E9].")

    result = _service(retrieval, llm).answer("token", AnswerRequest(query="invoice?"))

    assert result.citations == ()
    assert "no_valid_citations" in result.warnings
