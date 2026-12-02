"""RAG answer use case: retrieve evidence, build context, generate, cite."""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from rosalind_contracts import RetrievalRequest, RetrievalResponse

from rosalind_rag.application.citations import INSUFFICIENT_EVIDENCE, parse_citations
from rosalind_rag.application.context import build_context
from rosalind_rag.application.ports import LLM, RetrievalClient
from rosalind_rag.application.prompt import SYSTEM_PROMPT, build_user_prompt
from rosalind_rag.domain.answer import AnswerRequest, AnswerResponse, Citation

__all__ = ["AnswerConfig", "AnswerService", "InvalidAnswerRequest"]

_ABSTENTION = "I don't have enough evidence in your data to answer that confidently."


class InvalidAnswerRequest(Exception):
    """A malformed answer request; mapped to HTTP 422."""

    def __init__(self, field_name: str | None, message: str) -> None:
        super().__init__(message)
        self.field_name = field_name
        self.message = message


@dataclass(frozen=True, slots=True)
class AnswerConfig:
    max_context_tokens: int
    max_limit: int
    max_query_chars: int


class AnswerService:
    def __init__(
        self,
        *,
        config: AnswerConfig,
        retrieval: RetrievalClient,
        llm: LLM,
    ) -> None:
        self._config = config
        self._retrieval = retrieval
        self._llm = llm

    def answer(self, token: str, request: AnswerRequest) -> AnswerResponse:
        query = request.query.strip()
        if not query:
            raise InvalidAnswerRequest("query", "query must not be empty")
        if len(query) > self._config.max_query_chars:
            query = query[: self._config.max_query_chars]

        limit = min(max(1, request.limit), self._config.max_limit)
        budget = request.max_context_tokens or self._config.max_context_tokens
        budget = min(budget, self._config.max_context_tokens)

        retrieval_request = RetrievalRequest(
            query=query,
            mode=request.mode,
            view="full",
            limit=limit,
            max_context_tokens=budget,
            filters=request.filters,
        )
        retrieval = self._retrieval.search(token, retrieval_request)
        warnings = [f"retrieval:{warning.code}" for warning in retrieval.warnings]

        if not retrieval.results:
            return _abstain(retrieval, warnings)

        context = build_context(retrieval.results, max_tokens=budget)
        if not context.blocks:
            warnings.append("context_empty")
            return _abstain(retrieval, warnings)
        if context.skipped:
            warnings.append("context_truncated")

        result = self._llm.generate(
            system=SYSTEM_PROMPT,
            user=build_user_prompt(query, context.blocks),
        )
        if INSUFFICIENT_EVIDENCE in result.text:
            return _abstain(retrieval, warnings, model=result.model)

        citations: tuple[Citation, ...] = parse_citations(result.text, context.blocks)
        if not citations:
            warnings.append("no_valid_citations")
        return AnswerResponse(
            request_id=str(uuid.uuid4()),
            retrieval_request_id=retrieval.request_id,
            answer=result.text.strip(),
            citations=citations,
            insufficient_evidence=False,
            warnings=tuple(warnings),
            model=result.model,
        )


def _abstain(
    retrieval: RetrievalResponse,
    warnings: list[str],
    *,
    model: str | None = None,
) -> AnswerResponse:
    return AnswerResponse(
        request_id=str(uuid.uuid4()),
        retrieval_request_id=retrieval.request_id,
        answer=_ABSTENTION,
        citations=(),
        insufficient_evidence=True,
        warnings=tuple(warnings),
        model=model,
    )
