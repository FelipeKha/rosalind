"""Request/response schemas for the retrieval HTTP API.

Pydantic is for the boundary only; the application uses plain domain values.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class IngestionStatusModel(BaseModel):
    emails_captured: int
    contents_extracted: int
    resources_indexed: int
    chunks_indexed: int


class SearchFiltersModel(BaseModel):
    """Lists are OR within a field; different fields are AND."""

    model_config = ConfigDict(extra="forbid")

    sender: list[str] | None = None
    recipient: list[str] | None = None
    participant: list[str] | None = None
    date_from: date | None = None
    date_before: date | None = None
    has_attachment: bool | None = None
    thread_of: uuid.UUID | None = None
    source_accounts: list[uuid.UUID] | None = None
    include_trash_spam: bool = False


class SearchRequestModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str | None = None
    keywords: str | None = None
    filters: SearchFiltersModel = Field(default_factory=SearchFiltersModel)
    sort: Literal["relevance", "date_desc", "date_asc"] | None = None
    group_by: Literal["message", "thread"] = "message"
    view: Literal["metadata", "snippet", "full"] = "snippet"
    limit: int = Field(default=10, ge=1)
    cursor: str | None = None
    mode: Literal["hybrid", "lexical", "semantic"] = "hybrid"


class EvidenceModel(BaseModel):
    resource_id: uuid.UUID
    chunk_id: uuid.UUID
    thread_id: str | None = None
    source_account_id: uuid.UUID
    subject: str | None = None
    sender: str
    recipients: list[str] = Field(default_factory=list)
    sent_at: datetime | None = None
    matched_in: str
    chunk_kind: str
    seq: int
    score: float | None = None
    snippet: str | None = None
    text: str | None = None


class WarningModel(BaseModel):
    code: str
    message: str
    field_name: str | None = None
    suggestion: str | None = None


class SearchResponseModel(BaseModel):
    request_id: uuid.UUID
    environment_id: uuid.UUID
    mode_effective: str
    results: list[EvidenceModel] = Field(default_factory=list)
    applied_filters: dict[str, Any] = Field(default_factory=dict)
    warnings: list[WarningModel] = Field(default_factory=list)
    next_cursor: str | None = None
    total_estimate: int | None = None


class EmailAttachmentModel(BaseModel):
    filename: str | None = None
    mime_type: str | None = None
    size_bytes: int | None = None
    extraction_status: str


class EmailContentModel(BaseModel):
    resource_id: uuid.UUID
    thread_id: str | None = None
    source_account_id: uuid.UUID
    subject: str | None = None
    sender: str
    recipients: list[str] = Field(default_factory=list)
    sent_at: datetime | None = None
    body_text: str
    truncated: bool
    attachments: list[EmailAttachmentModel] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
