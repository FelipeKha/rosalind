from __future__ import annotations

import uuid
from datetime import UTC, datetime

from rosalind_retrieval.application.ports import (
    ActiveProfile,
    DataEnvironment,
    EvidenceMeta,
    ListResult,
    QueryEmbedder,
    Reranker,
    RetrievalHit,
    VerifiedToken,
)
from rosalind_retrieval.application.search import SearchConfig, SearchService
from rosalind_retrieval.domain.search import (
    GroupBy,
    ResolvedFilters,
    ResultView,
    SearchFilters,
    SearchMode,
    SearchRequest,
    SortOrder,
)

ACCOUNT_ID = uuid.uuid4()
ENVIRONMENT_ID = uuid.uuid4()
SOURCE_ACCOUNT_ID = uuid.uuid4()
RESOURCE_A = uuid.uuid4()
RESOURCE_B = uuid.uuid4()
CHUNK_A = uuid.uuid4()
CHUNK_B = uuid.uuid4()
CHUNK_C = uuid.uuid4()


class FakePrincipalResolver:
    def resolve(self, issuer: str, subject: str) -> uuid.UUID:
        return ACCOUNT_ID


class FakeEnvironmentResolver:
    def resolve(self, account_id: uuid.UUID) -> DataEnvironment:
        return DataEnvironment(id=ENVIRONMENT_ID, database_url="postgresql://fake")


class FakeEmbedder:
    model_id = "fake-model"
    dimensions = 3

    def embed_query(self, text: str) -> list[float]:
        return [1.0, 0.0, 0.0]


class BrokenEmbedder:
    model_id = "fake-model"
    dimensions = 3

    def embed_query(self, text: str) -> list[float]:
        raise RuntimeError("model unavailable")


class FakeUoW:
    def __init__(
        self,
        *,
        scope: frozenset[uuid.UUID] | None = None,
        profile: ActiveProfile | None = None,
        lexical: tuple[RetrievalHit, ...] = (),
        semantic: tuple[RetrievalHit, ...] = (),
        list_items: tuple[EvidenceMeta, ...] = (),
        list_total: int = 0,
        metas: dict[uuid.UUID, EvidenceMeta] | None = None,
        thread: str | None = None,
    ) -> None:
        self.scope = scope if scope is not None else frozenset({SOURCE_ACCOUNT_ID})
        self.profile = profile if profile is not None else _profile()
        self._lexical = lexical
        self._semantic = semantic
        self._list_items = list_items
        self._list_total = list_total
        self._metas = metas or {}
        self._thread = thread

    def __enter__(self) -> FakeUoW:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def close(self) -> None:
        pass

    def source_account_ids(self) -> frozenset[uuid.UUID]:
        return self.scope

    def active_profile(self) -> ActiveProfile | None:
        return self.profile

    def resolve_thread(
        self, message_id: uuid.UUID, source_account_ids: frozenset[uuid.UUID]
    ) -> str | None:
        return self._thread

    def lexical(
        self,
        *,
        query: str,
        filters: ResolvedFilters,
        source_account_ids: frozenset[uuid.UUID],
        profile: ActiveProfile,
        limit: int,
    ) -> tuple[RetrievalHit, ...]:
        return self._lexical

    def semantic(
        self,
        *,
        vector: list[float],
        dimensions: int,
        filters: ResolvedFilters,
        source_account_ids: frozenset[uuid.UUID],
        profile: ActiveProfile,
        limit: int,
    ) -> tuple[RetrievalHit, ...]:
        return self._semantic

    def list_messages(
        self,
        *,
        filters: ResolvedFilters,
        source_account_ids: frozenset[uuid.UUID],
        profile: ActiveProfile,
        sort: SortOrder,
        limit: int,
        keyset: tuple[datetime, uuid.UUID] | None,
    ) -> ListResult:
        return ListResult(items=self._list_items, total=self._list_total)

    def hydrate(
        self,
        *,
        chunk_ids: tuple[uuid.UUID, ...],
        source_account_ids: frozenset[uuid.UUID],
        include_trash_spam: bool,
    ) -> dict[uuid.UUID, EvidenceMeta]:
        return {cid: self._metas[cid] for cid in chunk_ids if cid in self._metas}

    def get_email(
        self,
        *,
        resource_id: uuid.UUID,
        source_account_ids: frozenset[uuid.UUID],
        max_chars: int,
    ) -> None:
        return None


def _profile() -> ActiveProfile:
    return ActiveProfile(
        chunking_profile_id=uuid.uuid4(),
        embedding_profile_id=uuid.uuid4(),
        model_name="fake-model",
        model_revision="rev",
        dimensions=3,
    )


def _meta(chunk: uuid.UUID, resource: uuid.UUID) -> EvidenceMeta:
    return EvidenceMeta(
        chunk_id=chunk,
        resource_id=resource,
        source_account_id=SOURCE_ACCOUNT_ID,
        thread_id=f"thread-{resource}",
        subject="Subject",
        sender="a@example.test",
        recipients=("b@example.test",),
        sent_at=datetime(2026, 1, 1, tzinfo=UTC),
        chunk_kind="email_body",
        seq=0,
        text="The invoice number is 123.",
    )


def _config() -> SearchConfig:
    return SearchConfig(
        max_limit=25,
        lexical_k=10,
        semantic_k=10,
        fused_k=10,
        window_k=10,
        rrf_k=60,
        lexical_weight=1.0,
        semantic_weight=1.0,
        max_chunks_per_item=2,
        snippet_max_chars=800,
        max_query_chars=1000,
        index_version="test",
        embedding_model_id="fake-model",
        embedding_dimensions=3,
        reranker=None,
        rerank_k=10,
        rerank_max_input_tokens=512,
    )


def _service(
    uow: FakeUoW,
    *,
    embedder: QueryEmbedder | None = None,
    reranker: Reranker | None = None,
) -> SearchService:
    return SearchService(
        config=_config(),
        principal_resolver=FakePrincipalResolver(),
        environment_resolver=FakeEnvironmentResolver(),
        uow_factory=lambda environment: uow,
        embedder=embedder,
        reranker=reranker,
    )


def _request(**overrides: object) -> SearchRequest:
    values: dict[str, object] = {
        "query": "invoice number",
        "keywords": None,
        "filters": SearchFilters(),
        "sort": None,
        "group_by": GroupBy.MESSAGE,
        "view": ResultView.SNIPPET,
        "limit": 10,
        "cursor": None,
        "mode": SearchMode.HYBRID,
    }
    values.update(overrides)
    return SearchRequest(**values)  # type: ignore[arg-type]


def _token() -> VerifiedToken:
    return VerifiedToken(issuer="iss", subject="sub")


def test_hybrid_fuses_and_groups_by_message() -> None:
    lexical = (
        RetrievalHit(chunk_id=CHUNK_A, resource_id=RESOURCE_A, rank=1, score=10.0),
        RetrievalHit(chunk_id=CHUNK_B, resource_id=RESOURCE_B, rank=2, score=8.0),
    )
    semantic = (
        RetrievalHit(
            chunk_id=CHUNK_B,
            resource_id=RESOURCE_B,
            rank=1,
            score=0.9,
            distance=0.1,
        ),
    )
    uow = FakeUoW(
        lexical=lexical,
        semantic=semantic,
        metas={
            CHUNK_A: _meta(CHUNK_A, RESOURCE_A),
            CHUNK_B: _meta(CHUNK_B, RESOURCE_B),
        },
    )

    response = _service(uow, embedder=FakeEmbedder()).search(_token(), _request())

    assert response.mode_effective is SearchMode.HYBRID
    assert [item.resource_id for item in response.results] == [
        RESOURCE_B,
        RESOURCE_A,
    ]
    assert response.results[0].snippet is not None


def test_list_path_paginates_with_a_cursor() -> None:
    items = tuple(_meta(uuid.uuid4(), uuid.uuid4()) for _ in range(3))
    uow = FakeUoW(list_items=items, list_total=3)
    request = _request(
        query=None,
        filters=SearchFilters(sender=frozenset({"a@example.test"})),
        limit=2,
    )

    response = _service(uow).search(_token(), request)

    assert len(response.results) == 2
    assert response.next_cursor is not None
    assert response.total_estimate == 3


def test_semantic_unavailable_degrades_to_lexical() -> None:
    lexical = (
        RetrievalHit(chunk_id=CHUNK_A, resource_id=RESOURCE_A, rank=1, score=10.0),
    )
    uow = FakeUoW(lexical=lexical, metas={CHUNK_A: _meta(CHUNK_A, RESOURCE_A)})

    response = _service(uow, embedder=None).search(
        _token(), _request(mode=SearchMode.SEMANTIC)
    )

    assert response.mode_effective is SearchMode.LEXICAL
    assert {warning.code for warning in response.warnings} == {"mode_degraded"}
    assert len(response.results) == 1


def test_semantic_failure_falls_back_to_lexical() -> None:
    lexical = (
        RetrievalHit(chunk_id=CHUNK_A, resource_id=RESOURCE_A, rank=1, score=10.0),
    )
    uow = FakeUoW(lexical=lexical, metas={CHUNK_A: _meta(CHUNK_A, RESOURCE_A)})

    response = _service(uow, embedder=BrokenEmbedder()).search(
        _token(), _request(mode=SearchMode.SEMANTIC)
    )

    assert response.mode_effective is SearchMode.LEXICAL
    assert len(response.results) == 1
    assert {warning.code for warning in response.warnings} == {"mode_degraded"}


def test_empty_scope_returns_no_results() -> None:
    uow = FakeUoW(scope=frozenset())
    response = _service(uow).search(_token(), _request())
    assert response.results == ()


def test_requested_source_accounts_cannot_expand_scope() -> None:
    uow = FakeUoW()
    request = _request(filters=SearchFilters(source_accounts=frozenset({uuid.uuid4()})))
    response = _service(uow).search(_token(), request)
    assert response.results == ()


class BrokenReranker:
    version = "fake-reranker/v1"

    def rerank(self, query: str, passages: tuple[str, ...]) -> tuple[float, ...]:
        raise RuntimeError("reranker unavailable")


def test_reranker_reorders_by_score() -> None:
    lexical = (
        RetrievalHit(chunk_id=CHUNK_A, resource_id=RESOURCE_A, rank=1, score=10.0),
        RetrievalHit(chunk_id=CHUNK_B, resource_id=RESOURCE_B, rank=2, score=8.0),
    )
    metas = {
        CHUNK_A: _meta(CHUNK_A, RESOURCE_A),
        CHUNK_B: _meta(CHUNK_B, RESOURCE_B),
    }

    class ScoreByResource:
        version = "fake-reranker/v1"

        def rerank(self, query: str, passages: tuple[str, ...]) -> tuple[float, ...]:
            return tuple(0.9 if i == 1 else 0.1 for i, _passage in enumerate(passages))

    uow = FakeUoW(lexical=lexical, metas=metas)
    response = _service(uow, reranker=ScoreByResource()).search(
        _token(), _request(query="invoice", mode=SearchMode.LEXICAL)
    )

    assert [item.resource_id for item in response.results] == [
        RESOURCE_B,
        RESOURCE_A,
    ]
    assert response.results[0].score == 0.9


def test_reranker_failure_falls_back_to_fused_order() -> None:
    lexical = (
        RetrievalHit(chunk_id=CHUNK_A, resource_id=RESOURCE_A, rank=1, score=10.0),
        RetrievalHit(chunk_id=CHUNK_B, resource_id=RESOURCE_B, rank=2, score=8.0),
    )
    metas = {
        CHUNK_A: _meta(CHUNK_A, RESOURCE_A),
        CHUNK_B: _meta(CHUNK_B, RESOURCE_B),
    }
    uow = FakeUoW(lexical=lexical, metas=metas)
    response = _service(uow, reranker=BrokenReranker()).search(
        _token(), _request(query="invoice", mode=SearchMode.LEXICAL)
    )

    assert [item.resource_id for item in response.results] == [
        RESOURCE_A,
        RESOURCE_B,
    ]
    assert {warning.code for warning in response.warnings} == {"rerank_skipped"}
