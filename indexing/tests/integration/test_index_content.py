from __future__ import annotations

import json
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

from rosalind_indexing.application.services.delete_indexed_resource import (
    DeleteIndexedResourceService,
)
from rosalind_indexing.application.services.index_content import IndexContentService
from rosalind_indexing.domain.chunks import ChunkingParams
from rosalind_indexing.domain.embedding import EmbeddingSpace, Vector
from rosalind_indexing.persistence import IndexingUnitOfWork, create_session_factory

PROJECT_ROOT = Path(__file__).resolve().parents[2]
ACCOUNT = uuid.UUID("22222222-2222-2222-2222-222222222222")
RESOURCE = uuid.UUID("33333333-3333-3333-3333-333333333333")
CONTENT = uuid.UUID("55555555-5555-5555-5555-555555555555")

_SOURCE_DDL = """
CREATE SCHEMA IF NOT EXISTS source;
CREATE TABLE IF NOT EXISTS source.emails (
    id UUID PRIMARY KEY,
    source_account_id UUID NOT NULL,
    source_email_id TEXT NOT NULL,
    source_generation BIGINT NOT NULL,
    source_status TEXT NOT NULL,
    subject TEXT,
    sent_at TIMESTAMPTZ,
    received_at TIMESTAMPTZ,
    has_attachment BOOLEAN NOT NULL,
    participants JSONB NOT NULL,
    keywords JSONB NOT NULL
);
"""

_CONTENT_DDL = """
CREATE SCHEMA IF NOT EXISTS content;
CREATE TABLE IF NOT EXISTS content.extracted_contents (
    id UUID PRIMARY KEY,
    resource_id UUID NOT NULL,
    source_generation BIGINT NOT NULL,
    content_kind TEXT NOT NULL,
    attachment_id UUID,
    extracted_content_hash TEXT NOT NULL,
    normalised_text TEXT,
    is_active BOOLEAN NOT NULL
);
CREATE TABLE IF NOT EXISTS content.attachments (
    id UUID PRIMARY KEY,
    resource_id UUID NOT NULL,
    source_generation BIGINT NOT NULL,
    filename TEXT,
    detected_mime TEXT,
    page_count INTEGER,
    truncated BOOLEAN NOT NULL
);
"""


class CharCounter:
    @property
    def version(self) -> str:
        return "char/1"

    def count(self, text: str) -> int:
        return len(text)

    def split_boundaries(self, text: str, max_tokens: int) -> list[int]:
        if not text:
            return [0]
        bounds = list(range(0, len(text), max_tokens))
        if bounds[-1] != len(text):
            bounds.append(len(text))
        return bounds


class FakeEmbedder:
    def __init__(self) -> None:
        self._space = EmbeddingSpace(
            name="fake",
            model_id="fake/model",
            revision="r1",
            dtype="float16",
            dimension=1024,
            normalized=True,
            column="emb",
        )

    @property
    def space(self) -> EmbeddingSpace:
        return self._space

    @property
    def locality(self) -> str:
        return "local"

    @property
    def host(self) -> str:
        return "test"

    @property
    def device_class(self) -> str:
        return "cpu"

    def embed_documents(self, texts: list[str]) -> list[Vector]:
        return [[1.0] + [0.0] * 1023 for _ in texts]

    def embed_query(self, text: str) -> Vector:
        return [1.0] + [0.0] * 1023

    def warmup(self) -> None:
        return None


def _docker_available() -> bool:
    if shutil.which("docker") is None:
        return False
    try:
        result = subprocess.run(
            ["docker", "info"], capture_output=True, timeout=10, check=False
        )
    except OSError, subprocess.SubprocessError:
        return False
    return result.returncode == 0


pytestmark = pytest.mark.skipif(
    not _docker_available(), reason="Docker daemon is not available"
)


def _apply_indexing_migrations(url: str) -> None:
    engine = create_engine(url)
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(PROJECT_ROOT / "migrations"))
    config.set_main_option("sqlalchemy.url", url)
    with engine.connect() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
    engine.dispose()


def _seed(url: str) -> None:
    engine = create_engine(url)
    with engine.begin() as connection:
        connection.execute(text(_SOURCE_DDL))
        connection.execute(text(_CONTENT_DDL))
        connection.execute(
            text(
                "INSERT INTO source.emails (id, source_account_id, "
                "source_email_id, source_generation, source_status, subject, "
                "sent_at, received_at, has_attachment, participants, keywords) "
                "VALUES (:id, :account, 'e1', 3, 'active', 'Quarterly plan', "
                "now(), NULL, false, CAST(:participants AS jsonb), '{}')"
            ),
            {
                "id": RESOURCE,
                "account": ACCOUNT,
                "participants": json.dumps(
                    [
                        {
                            "role": "from",
                            "name": "Alex",
                            "address": "alex@example.test",
                            "seq": 0,
                        }
                    ]
                ),
            },
        )
        connection.execute(
            text(
                "INSERT INTO content.extracted_contents (id, resource_id, "
                "source_generation, content_kind, attachment_id, "
                "extracted_content_hash, normalised_text, is_active) VALUES "
                "(:id, :resource, 3, 'email_body', NULL, 'sha256:abc', "
                "'Hello from the quarterly plan', true)"
            ),
            {"id": CONTENT, "resource": RESOURCE},
        )
    engine.dispose()


def _service() -> IndexContentService:
    return IndexContentService(
        counter=CharCounter(),
        params=ChunkingParams(
            target_tokens=80,
            max_tokens=120,
            overlap_tokens=20,
            min_tail_tokens=10,
        ),
        space=FakeEmbedder().space,
        embedding_profile_name="fake",
        embedder=FakeEmbedder(),
    )


def _count(url: str, sql: str) -> int:
    engine = create_engine(url)
    with engine.connect() as connection:
        value = connection.execute(text(sql)).scalar_one()
    engine.dispose()
    return int(value)


def test_index_update_delete_and_idempotency() -> None:
    from testcontainers.community.postgres import PostgresContainer

    with PostgresContainer("paradedb/paradedb:0.26.0-pg18", driver="psycopg") as pg:
        url = pg.get_connection_url()
        _apply_indexing_migrations(url)
        _seed(url)
        factory = create_session_factory(url)

        with IndexingUnitOfWork(factory) as unit:
            first = _service().index(
                uow=unit,
                environment_id=uuid.uuid4(),
                resource_id=RESOURCE,
                content_id=CONTENT,
                source_generation=3,
                content_hash="sha256:abc",
                content_kind="email_body",
                attachment_id=None,
            )
        assert first.status == "indexed"
        assert first.chunk_count == 1
        assert _count(url, "SELECT count(*) FROM indexing.chunks") == 1
        assert _count(url, "SELECT count(*) FROM indexing.embeddings") == 1
        assert _count(url, "SELECT count(*) FROM indexing.indexing_runs") == 1
        assert (
            _count(
                url,
                "SELECT count(*) FROM indexing.outbox_events "
                "WHERE event_type = 'indexing.completed'",
            )
            == 1
        )
        assert (
            _count(
                url,
                "SELECT count(*) FROM indexing.embeddings "
                "WHERE vector_dims(vector::vector) = 1024",
            )
            == 1
        )

        with IndexingUnitOfWork(factory) as unit:
            again = _service().index(
                uow=unit,
                environment_id=uuid.uuid4(),
                resource_id=RESOURCE,
                content_id=CONTENT,
                source_generation=3,
                content_hash="sha256:abc",
                content_kind="email_body",
                attachment_id=None,
            )
        assert again.status == "already_indexed"
        assert _count(url, "SELECT count(*) FROM indexing.chunks") == 1

        with IndexingUnitOfWork(factory) as unit:
            stale = _service().index(
                uow=unit,
                environment_id=uuid.uuid4(),
                resource_id=RESOURCE,
                content_id=CONTENT,
                source_generation=2,
                content_hash="sha256:abc",
                content_kind="email_body",
                attachment_id=None,
            )
        assert stale.status == "stale"

        # A newer source generation is indexable alongside the old one.
        new_content = uuid.uuid4()
        engine = create_engine(url)
        with engine.begin() as connection:
            connection.execute(
                text("UPDATE source.emails SET source_generation = 4 WHERE id = :id"),
                {"id": RESOURCE},
            )
            connection.execute(
                text(
                    "INSERT INTO content.extracted_contents (id, resource_id, "
                    "source_generation, content_kind, attachment_id, "
                    "extracted_content_hash, normalised_text, is_active) VALUES "
                    "(:id, :resource, 4, 'email_body', NULL, 'sha256:def', "
                    "'Updated quarterly plan', true)"
                ),
                {"id": new_content, "resource": RESOURCE},
            )
        engine.dispose()

        with IndexingUnitOfWork(factory) as unit:
            newer = _service().index(
                uow=unit,
                environment_id=uuid.uuid4(),
                resource_id=RESOURCE,
                content_id=new_content,
                source_generation=4,
                content_hash="sha256:def",
                content_kind="email_body",
                attachment_id=None,
            )
        assert newer.status == "indexed"
        assert _count(url, "SELECT count(*) FROM indexing.chunks") == 2

        with IndexingUnitOfWork(factory) as unit:
            stale_delete = DeleteIndexedResourceService().delete(
                uow=unit,
                resource_id=RESOURCE,
                source_generation=3,
                reason="destroyed",
            )
        assert stale_delete.status == "stale"

        with IndexingUnitOfWork(factory) as unit:
            deleted = DeleteIndexedResourceService().delete(
                uow=unit,
                resource_id=RESOURCE,
                source_generation=4,
                reason="destroyed",
            )
        assert deleted.status == "deleted"
        assert deleted.deleted_chunks == 2
        assert _count(url, "SELECT count(*) FROM indexing.chunks") == 0
        assert _count(url, "SELECT count(*) FROM indexing.embeddings") == 0


def _query_one(url: str, sql: str) -> object:
    engine = create_engine(url)
    with engine.connect() as connection:
        value = connection.execute(text(sql)).scalar_one()
    engine.dispose()
    return value


def test_reindex_blue_green_and_reconcile() -> None:
    from testcontainers.community.postgres import PostgresContainer

    with PostgresContainer("paradedb/paradedb:0.26.0-pg18", driver="psycopg") as pg:
        url = pg.get_connection_url()
        _apply_indexing_migrations(url)
        _seed(url)
        factory = create_session_factory(url)

        first_service = _service()
        with IndexingUnitOfWork(factory) as unit:
            first = first_service.index(
                uow=unit,
                environment_id=uuid.uuid4(),
                resource_id=RESOURCE,
                content_id=CONTENT,
                source_generation=3,
                content_hash="sha256:abc",
                content_kind="email_body",
                attachment_id=None,
            )
        assert first.status == "indexed"
        first_chunking = first.chunking_profile_id
        assert first_chunking is not None
        assert _count(url, "SELECT count(*) FROM indexing.chunks") == 1
        assert str(
            _query_one(
                url,
                "SELECT chunking_profile_id FROM indexing.active_profiles "
                "WHERE resource_type = 'email'",
            )
        ) == str(first_chunking)

        # A second, differently-configured profile is built without activating.
        second_service = IndexContentService(
            counter=CharCounter(),
            params=ChunkingParams(
                target_tokens=100,
                max_tokens=160,
                overlap_tokens=20,
                min_tail_tokens=10,
            ),
            space=FakeEmbedder().space,
            embedding_profile_name="fake",
            embedder=FakeEmbedder(),
        )
        with IndexingUnitOfWork(factory) as unit:
            second = second_service.index(
                uow=unit,
                environment_id=uuid.uuid4(),
                resource_id=RESOURCE,
                content_id=CONTENT,
                source_generation=3,
                content_hash="sha256:abc",
                content_kind="email_body",
                attachment_id=None,
                activate=False,
            )
        assert second.status == "indexed"
        assert second.chunking_profile_id != first_chunking
        # Old and new representations coexist; active profile is unchanged.
        assert _count(url, "SELECT count(*) FROM indexing.chunks") == 2
        assert str(
            _query_one(
                url,
                "SELECT chunking_profile_id FROM indexing.active_profiles "
                "WHERE resource_type = 'email'",
            )
        ) == str(first_chunking)

        with IndexingUnitOfWork(factory) as unit:
            activated = second_service.activate(unit)
        assert activated[0] == second.chunking_profile_id
        assert str(
            _query_one(
                url,
                "SELECT chunking_profile_id FROM indexing.active_profiles "
                "WHERE resource_type = 'email'",
            )
        ) == str(second.chunking_profile_id)

        # Reconcile the active profile: everything is present.
        with IndexingUnitOfWork(factory) as unit:
            chunking_id, embedding_id = second_service.ensure_profiles(unit)
            summary = unit.reconcile.summary(
                chunking_profile_id=chunking_id,
                embedding_profile_id=embedding_id,
            )
        assert summary.missing_runs == 0
        assert summary.empty_runs == 0
        assert summary.residual_chunks == 0

        # A new active content row without a run is reported missing.
        engine = create_engine(url)
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO content.extracted_contents (id, resource_id, "
                    "source_generation, content_kind, attachment_id, "
                    "extracted_content_hash, normalised_text, is_active) VALUES "
                    "(:id, :resource, 3, 'email_body', NULL, 'sha256:ghi', "
                    "'Another body', true)"
                ),
                {"id": uuid.uuid4(), "resource": RESOURCE},
            )
        engine.dispose()
        with IndexingUnitOfWork(factory) as unit:
            chunking_id, embedding_id = second_service.ensure_profiles(unit)
            summary = unit.reconcile.summary(
                chunking_profile_id=chunking_id,
                embedding_profile_id=embedding_id,
            )
        assert summary.missing_runs == 1
