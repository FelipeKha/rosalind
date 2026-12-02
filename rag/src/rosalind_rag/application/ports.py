"""Ports the RAG application depends on (no HTTP, JWT or provider imports)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from rosalind_contracts import RetrievalRequest, RetrievalResponse

__all__ = [
    "LLM",
    "LLMError",
    "LLMResult",
    "LLMUnavailable",
    "RetrievalClient",
    "RetrievalError",
    "RetrievalForbidden",
    "RetrievalUnavailable",
    "TokenVerifier",
    "VerifiedToken",
]


@dataclass(frozen=True, slots=True)
class VerifiedToken:
    issuer: str
    subject: str
    client_id: str | None = None


@dataclass(frozen=True, slots=True)
class LLMResult:
    text: str
    model: str | None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None


class RetrievalError(Exception):
    """Base class for retrieval client failures."""


class RetrievalUnavailable(RetrievalError):
    """The retrieval service could not be reached or returned a server error."""


class RetrievalForbidden(RetrievalError):
    """The retrieval service rejected the forwarded credentials or scope."""


class LLMError(Exception):
    """Base class for generation failures."""


class LLMUnavailable(LLMError):
    """The model endpoint could not be reached or returned an invalid response."""


class TokenVerifier(Protocol):
    def verify(self, token: str) -> VerifiedToken | None: ...


class RetrievalClient(Protocol):
    def search(self, token: str, request: RetrievalRequest) -> RetrievalResponse:
        """Search through the retrieval service using the caller's token."""


class LLM(Protocol):
    def generate(self, *, system: str, user: str) -> LLMResult: ...
