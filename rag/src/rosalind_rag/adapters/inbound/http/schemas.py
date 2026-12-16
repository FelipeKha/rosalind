"""Request/response schemas for the RAG HTTP API."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class AnswerFiltersModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sender: list[str] | None = None
    recipient: list[str] | None = None
    participant: list[str] | None = None
    date_from: date | None = None
    date_before: date | None = None
    has_attachment: bool | None = None
    thread_of: str | None = None
    source_accounts: list[str] | None = None
    include_trash_spam: bool = False


class AnswerRequestModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1)
    mode: Literal["hybrid", "lexical", "semantic"] = "hybrid"
    limit: int = Field(default=10, ge=1)
    max_context_tokens: int | None = Field(default=None, ge=1)
    filters: AnswerFiltersModel = Field(default_factory=AnswerFiltersModel)


class LLMStatusModel(BaseModel):
    connected: bool
    model: str
    model_available: bool | None = None
    error_code: str | None = None


class CitationModel(BaseModel):
    marker: str
    resource_id: str
    chunk_id: str
    thread_id: str | None = None
    subject: str | None = None
    sender: str
    sent_at: str | None = None
    quoted_text: str


class AnswerResponseModel(BaseModel):
    request_id: str
    retrieval_request_id: str
    answer: str
    citations: list[CitationModel] = Field(default_factory=list)
    insufficient_evidence: bool
    warnings: list[str] = Field(default_factory=list)
    model: str | None = None
