"""Ports the retrieval application depends on.

The application layer imports only these Protocols and the domain values; all
SQLAlchemy, PyJWT, HTTP and model-runtime details live in adapters.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from rosalind_identity import VerifiedToken

from rosalind_retrieval.domain.email import EmailContent
from rosalind_retrieval.domain.search import ResolvedFilters, SortOrder

__all__ = [
    "ActiveProfile",
    "DataEnvironment",
    "EnvironmentResolver",
    "EvidenceMeta",
    "IngestionCounts",
    "IngestionStatusReader",
    "ListResult",
    "PrincipalResolver",
    "QueryEmbedder",
    "RerankBackendError",
    "RerankError",
    "Reranker",
    "RetrievalHit",
    "RetrievalUnitOfWork",
    "TokenVerifier",
    "UnitOfWorkFactory",
    "VerifiedToken",
]


@dataclass(frozen=True, slots=True)
class DataEnvironment:
    id: uuid.UUID
    database_url: str
    #: Changes when the tenant credential rotates. Part of the engine cache key
    #: so a rotated credential cannot be served from a stale pool.
    credential_version: str = "static"


@dataclass(frozen=True, slots=True)
class ActiveProfile:
    chunking_profile_id: uuid.UUID
    embedding_profile_id: uuid.UUID
    model_name: str | None
    model_revision: str | None
    dimensions: int | None


@dataclass(frozen=True, slots=True)
class RetrievalHit:
    chunk_id: uuid.UUID
    resource_id: uuid.UUID
    rank: int
    score: float
    distance: float | None = None


@dataclass(frozen=True, slots=True)
class EvidenceMeta:
    chunk_id: uuid.UUID
    resource_id: uuid.UUID
    source_account_id: uuid.UUID
    thread_id: str | None
    subject: str | None
    sender: str
    recipients: tuple[str, ...]
    sent_at: datetime | None
    chunk_kind: str
    seq: int
    text: str


@dataclass(frozen=True, slots=True)
class ListResult:
    items: tuple[EvidenceMeta, ...]
    total: int


@dataclass(frozen=True, slots=True)
class IngestionCounts:
    emails_captured: int
    contents_extracted: int
    resources_indexed: int
    chunks_indexed: int


class IngestionStatusReader(Protocol):
    def counts(self, environment: DataEnvironment) -> IngestionCounts: ...


class TokenVerifier(Protocol):
    def verify(self, token: str) -> VerifiedToken | None: ...


class PrincipalResolver(Protocol):
    def resolve(self, issuer: str, subject: str) -> uuid.UUID:
        """Return the account for a validated Keycloak identity."""


class EnvironmentResolver(Protocol):
    def resolve(self, account_id: uuid.UUID) -> DataEnvironment:
        """Return the active data environment for an account."""


class QueryEmbedder(Protocol):
    @property
    def model_id(self) -> str: ...

    @property
    def dimensions(self) -> int: ...

    def embed_query(self, text: str) -> list[float]: ...


class RerankError(Exception):
    """Reranking could not produce a valid result (invalid input/response)."""


class RerankBackendError(RerankError):
    """A transient reranker failure (timeout, outage) that should degrade."""


class Reranker(Protocol):
    @property
    def version(self) -> str: ...

    def rerank(self, query: str, passages: tuple[str, ...]) -> tuple[float, ...]:
        """Score each passage against the query; higher is better."""


class RetrievalUnitOfWork(Protocol):
    def __enter__(self) -> RetrievalUnitOfWork: ...

    def __exit__(self, *args: object) -> None: ...

    def close(self) -> None: ...

    def source_account_ids(self) -> frozenset[uuid.UUID]: ...

    def active_profile(self) -> ActiveProfile | None: ...

    def resolve_thread(
        self, message_id: uuid.UUID, source_account_ids: frozenset[uuid.UUID]
    ) -> str | None: ...

    def lexical(
        self,
        *,
        query: str,
        filters: ResolvedFilters,
        source_account_ids: frozenset[uuid.UUID],
        profile: ActiveProfile,
        limit: int,
    ) -> tuple[RetrievalHit, ...]: ...

    def semantic(
        self,
        *,
        vector: list[float],
        dimensions: int,
        filters: ResolvedFilters,
        source_account_ids: frozenset[uuid.UUID],
        profile: ActiveProfile,
        limit: int,
    ) -> tuple[RetrievalHit, ...]: ...

    def list_messages(
        self,
        *,
        filters: ResolvedFilters,
        source_account_ids: frozenset[uuid.UUID],
        profile: ActiveProfile,
        sort: SortOrder,
        limit: int,
        keyset: tuple[datetime, uuid.UUID] | None,
    ) -> ListResult: ...

    def hydrate(
        self,
        *,
        chunk_ids: tuple[uuid.UUID, ...],
        source_account_ids: frozenset[uuid.UUID],
        include_trash_spam: bool,
    ) -> dict[uuid.UUID, EvidenceMeta]: ...

    def get_email(
        self,
        *,
        resource_id: uuid.UUID,
        source_account_ids: frozenset[uuid.UUID],
        max_chars: int,
    ) -> EmailContent | None:
        """Return one email's bounded content, scoped to the account."""


class UnitOfWorkFactory(Protocol):
    def __call__(self, environment: DataEnvironment) -> RetrievalUnitOfWork: ...
