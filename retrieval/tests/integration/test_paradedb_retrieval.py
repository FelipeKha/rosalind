"""Integration tests for retrieval SQL against real ParadeDB + pgvector.

The schema here mirrors the parts of ``source``/``indexing`` the retrieval
service reads. The owning services' migrations remain authoritative; update this
DDL when those columns or indexes change.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from rosalind_retrieval.adapters.outbound.persistence.uow import (
    SqlRetrievalUnitOfWork,
    SqlUnitOfWorkFactory,
)
from rosalind_retrieval.application.ports import DataEnvironment
from rosalind_retrieval.domain.search import ResolvedFilters, SortOrder

ACCOUNT = uuid.UUID("22222222-2222-2222-2222-222222222222")
CHUNKING_PROFILE = uuid.UUID("33333333-3333-3333-3333-333333333333")
EMBEDDING_PROFILE = uuid.UUID("44444444-4444-4444-4444-444444444444")

E1 = uuid.UUID("10000000-0000-0000-0000-000000000001")
E2 = uuid.UUID("10000000-0000-0000-0000-000000000002")
E3 = uuid.UUID("10000000-0000-0000-0000-000000000003")
E4 = uuid.UUID("10000000-0000-0000-0000-000000000004")
E5 = uuid.UUID("10000000-0000-0000-0000-000000000005")
E6 = uuid.UUID("10000000-0000-0000-0000-000000000006")
C1 = uuid.UUID("20000000-0000-0000-0000-000000000001")
C2 = uuid.UUID("20000000-0000-0000-0000-000000000002")
C3 = uuid.UUID("20000000-0000-0000-0000-000000000003")
C4 = uuid.UUID("20000000-0000-0000-0000-000000000004")
C5 = uuid.UUID("20000000-0000-0000-0000-000000000005")
C6 = uuid.UUID("20000000-0000-0000-0000-000000000006")

_SENT_AT = datetime(2026, 1, 1, 9, 0, tzinfo=UTC)

_DDL = """
CREATE SCHEMA source;
CREATE TABLE source.source_accounts (
    id UUID PRIMARY KEY,
    connection_status TEXT NOT NULL
);
CREATE TABLE source.emails (
    id UUID PRIMARY KEY,
    source_account_id UUID NOT NULL,
    source_generation BIGINT NOT NULL,
    source_status TEXT NOT NULL,
    deleted_at TIMESTAMPTZ,
    source_thread_id TEXT,
    subject TEXT,
    sent_at TIMESTAMPTZ,
    received_at TIMESTAMPTZ,
    has_attachment BOOLEAN NOT NULL,
    participants JSONB NOT NULL,
    keywords JSONB NOT NULL
);

CREATE SCHEMA content;
CREATE TABLE content.extracted_contents (
    id UUID PRIMARY KEY,
    resource_id UUID NOT NULL,
    source_generation BIGINT NOT NULL,
    content_kind TEXT NOT NULL,
    attachment_id UUID,
    normalised_text TEXT,
    raw_text TEXT,
    is_active BOOLEAN NOT NULL,
    created_at TIMESTAMPTZ NOT NULL
);
CREATE TABLE content.attachments (
    id UUID PRIMARY KEY,
    resource_id UUID NOT NULL,
    source_generation BIGINT NOT NULL,
    part_index INTEGER NOT NULL,
    filename TEXT,
    detected_mime TEXT,
    size_bytes BIGINT NOT NULL,
    extraction_status TEXT NOT NULL
);

CREATE SCHEMA indexing;
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_search;
CREATE TABLE indexing.chunking_profiles (
    id UUID PRIMARY KEY,
    name TEXT NOT NULL,
    version TEXT NOT NULL,
    resource_type TEXT NOT NULL,
    configuration JSONB NOT NULL,
    configuration_hash TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL
);
CREATE TABLE indexing.embedding_profiles (
    id UUID PRIMARY KEY,
    name TEXT NOT NULL,
    model_name TEXT NOT NULL,
    model_revision TEXT NOT NULL,
    dimensions INTEGER NOT NULL,
    status TEXT NOT NULL
);
CREATE TABLE indexing.chunks (
    id UUID PRIMARY KEY,
    resource_id UUID NOT NULL,
    resource_type TEXT NOT NULL,
    source_account_id UUID NOT NULL,
    content_id UUID NOT NULL,
    source_generation BIGINT NOT NULL,
    chunk_kind TEXT NOT NULL,
    attachment_id UUID,
    chunking_profile_id UUID NOT NULL,
    seq INTEGER NOT NULL,
    text TEXT NOT NULL,
    text_for_index TEXT NOT NULL,
    text_sha256 TEXT NOT NULL,
    token_count INTEGER NOT NULL,
    language TEXT,
    provenance JSONB NOT NULL,
    sent_at TIMESTAMPTZ,
    sender_handle TEXT NOT NULL,
    recipient_handles TEXT[] NOT NULL,
    participant_handles TEXT[] NOT NULL,
    direction TEXT NOT NULL,
    has_attachment BOOLEAN NOT NULL,
    is_trash_or_spam BOOLEAN NOT NULL,
    tags TEXT[] NOT NULL,
    created_at TIMESTAMPTZ NOT NULL
);
CREATE TABLE indexing.embeddings (
    id UUID PRIMARY KEY,
    chunk_id UUID NOT NULL,
    embedding_profile_id UUID NOT NULL,
    vector HALFVEC(3) NOT NULL,
    text_sha256 TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL
);
CREATE TABLE indexing.resource_index_state (
    resource_id UUID PRIMARY KEY,
    current_generation BIGINT NOT NULL,
    current_content_id UUID,
    availability_status TEXT NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL
);
CREATE TABLE indexing.active_profiles (
    resource_type TEXT PRIMARY KEY,
    chunking_profile_id UUID NOT NULL,
    embedding_profile_id UUID NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX indexing_chunks_bm25 ON indexing.chunks USING bm25 (
    id, text_for_index, has_attachment, is_trash_or_spam,
    (sender_handle::pdb.literal), (direction::pdb.literal), (language::pdb.literal)
);
"""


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


class Sessions:
    def __init__(self, engine: object) -> None:
        self._engine = engine

    def session(self, environment: DataEnvironment) -> Session:
        return Session(self._engine)  # type: ignore[arg-type]


def _seed(url: str) -> None:
    engine = create_engine(url)
    with engine.begin() as connection:
        connection.execute(text(_DDL))
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO source.source_accounts (id, connection_status) "
                "VALUES (:id, 'active')"
            ),
            {"id": str(ACCOUNT)},
        )
        for email_id, generation, status, thread, subject, deleted in (
            (E1, 1, "active", "t1", "Invoice", None),
            (E2, 1, "active", "t2", "Meeting", None),
            (E3, 1, "deleted", "t3", "Invoice deleted", _SENT_AT),
            (E4, 1, "trashed", "t4", "Invoice trashed", None),
            (E5, 2, "active", "t5", "Invoice stale", None),
            (E6, 1, "active", "t6", "Invoice stale embedding", None),
        ):
            connection.execute(
                text(
                    "INSERT INTO source.emails (id, source_account_id, "
                    "source_generation, source_status, deleted_at, "
                    "source_thread_id, subject, sent_at, received_at, "
                    "has_attachment, participants, keywords) VALUES "
                    "(:id, :account, :generation, :status, :deleted, :thread, "
                    ":subject, :sent_at, NULL, false, CAST(:participants AS jsonb), "
                    "'{}')"
                ),
                {
                    "id": str(email_id),
                    "account": str(ACCOUNT),
                    "generation": generation,
                    "status": status,
                    "deleted": deleted,
                    "thread": thread,
                    "subject": subject,
                    "sent_at": _SENT_AT,
                    "participants": json.dumps(
                        [
                            {
                                "role": "from",
                                "name": "Alice",
                                "address": "alice@example.test",
                                "seq": 0,
                            }
                        ]
                    ),
                },
            )

        connection.execute(
            text(
                "INSERT INTO indexing.chunking_profiles "
                "(id, name, version, resource_type, configuration, "
                "configuration_hash, created_at) VALUES "
                "(:id, 'email', 'test', 'email', '{}', 'test', now())"
            ),
            {"id": str(CHUNKING_PROFILE)},
        )
        connection.execute(
            text(
                "INSERT INTO indexing.embedding_profiles "
                "(id, name, model_name, model_revision, dimensions, status) "
                "VALUES (:id, 'test', 'test-model', 'r1', 3, 'active')"
            ),
            {"id": str(EMBEDDING_PROFILE)},
        )
        connection.execute(
            text(
                "INSERT INTO indexing.active_profiles "
                "(resource_type, chunking_profile_id, embedding_profile_id, "
                "updated_at) VALUES ('email', :chunking, :embedding, now())"
            ),
            {
                "chunking": str(CHUNKING_PROFILE),
                "embedding": str(EMBEDDING_PROFILE),
            },
        )

        chunks = (
            (C1, E1, 1, "invoice number 123", False),
            (C2, E2, 1, "team meeting notes", False),
            (C3, E3, 1, "invoice deleted", False),
            (C4, E4, 1, "invoice trashed", True),
            (C5, E5, 1, "invoice stale", False),
            (C6, E6, 1, "invoice stale embedding", False),
        )
        for chunk_id, resource_id, generation, body, trash in chunks:
            connection.execute(
                text(
                    "INSERT INTO indexing.chunks "
                    "(id, resource_id, resource_type, source_account_id, "
                    "content_id, source_generation, chunk_kind, attachment_id, "
                    "chunking_profile_id, seq, text, text_for_index, "
                    "text_sha256, token_count, language, provenance, sent_at, "
                    "sender_handle, recipient_handles, participant_handles, "
                    "direction, has_attachment, is_trash_or_spam, tags, "
                    "created_at) VALUES "
                    "(:id, :resource, 'email', :account, :content, :generation, "
                    "'email_body', NULL, :profile, 0, :text, :text, :sha, 5, "
                    "'en', '{}', :sent_at, 'alice@example.test', "
                    "CAST(ARRAY['bob@example.test'] AS text[]), "
                    "CAST(ARRAY['alice@example.test','bob@example.test'] AS text[]), "
                    "'received', false, :trash, CAST(ARRAY[] AS text[]), now())"
                ),
                {
                    "id": str(chunk_id),
                    "resource": str(resource_id),
                    "account": str(ACCOUNT),
                    "content": str(uuid.uuid4()),
                    "generation": generation,
                    "profile": str(CHUNKING_PROFILE),
                    "text": body,
                    "sha": f"sha-{chunk_id}",
                    "sent_at": _SENT_AT,
                    "trash": trash,
                },
            )

        vectors = {
            C1: ("[1,0,0]", "sha-" + str(C1)),
            C2: ("[0,1,0]", "sha-" + str(C2)),
            C3: ("[1,0,0]", "sha-" + str(C3)),
            C4: ("[1,0,0]", "sha-" + str(C4)),
            C5: ("[1,0,0]", "sha-" + str(C5)),
            C6: ("[1,0,0]", "mismatch"),
        }
        for chunk_id, (vector, sha) in vectors.items():
            connection.execute(
                text(
                    "INSERT INTO indexing.embeddings "
                    "(id, chunk_id, embedding_profile_id, vector, text_sha256, "
                    "created_at) VALUES (:id, :chunk, :profile, "
                    "CAST(:vector AS halfvec(3)), :sha, now())"
                ),
                {
                    "id": str(uuid.uuid4()),
                    "chunk": str(chunk_id),
                    "profile": str(EMBEDDING_PROFILE),
                    "vector": vector,
                    "sha": sha,
                },
            )

        states = (
            (E1, 1),
            (E2, 1),
            (E3, 1),
            (E4, 1),
            (E5, 2),
            (E6, 1),
        )
        for resource_id, generation in states:
            connection.execute(
                text(
                    "INSERT INTO indexing.resource_index_state "
                    "(resource_id, current_generation, current_content_id, "
                    "availability_status, updated_at) VALUES "
                    "(:resource, :generation, NULL, 'active', now())"
                ),
                {"resource": str(resource_id), "generation": generation},
            )
    engine.dispose()


def _uow(url: str) -> SqlRetrievalUnitOfWork:
    engine = create_engine(url)
    factory = SqlUnitOfWorkFactory(Sessions(engine))
    environment = DataEnvironment(id=uuid.uuid4(), database_url=url)
    return factory(environment)


def _seed_environment() -> Any:
    from testcontainers.community.postgres import PostgresContainer

    return PostgresContainer("paradedb/paradedb:0.26.0-pg18", driver="psycopg")


def test_lexical_respects_lifecycle_and_trash() -> None:
    with _seed_environment() as pg:
        url = pg.get_connection_url()
        _seed(url)
        with _uow(url) as uow:
            profile = uow.active_profile()
            assert profile is not None
            hits = uow.lexical(
                query="invoice",
                filters=ResolvedFilters(),
                source_account_ids=frozenset({ACCOUNT}),
                profile=profile,
                limit=10,
            )
            assert {hit.chunk_id for hit in hits} == {C1, C6}

            with_trash = uow.lexical(
                query="invoice",
                filters=ResolvedFilters(include_trash_spam=True),
                source_account_ids=frozenset({ACCOUNT}),
                profile=profile,
                limit=10,
            )
            assert C4 in {hit.chunk_id for hit in with_trash}


def test_semantic_excludes_stale_and_mismatched_embeddings() -> None:
    with _seed_environment() as pg:
        url = pg.get_connection_url()
        _seed(url)
        with _uow(url) as uow:
            profile = uow.active_profile()
            assert profile is not None
            hits = uow.semantic(
                vector=[1.0, 0.0, 0.0],
                dimensions=3,
                filters=ResolvedFilters(),
                source_account_ids=frozenset({ACCOUNT}),
                profile=profile,
                limit=10,
            )
            found = {hit.chunk_id for hit in hits}
            assert C1 in found
            assert C3 not in found  # deleted
            assert C4 not in found  # trashed
            assert C5 not in found  # stale generation
            assert C6 not in found  # stale embedding hash


def test_list_and_hydrate_apply_scope_and_generation_checks() -> None:
    with _seed_environment() as pg:
        url = pg.get_connection_url()
        _seed(url)
        with _uow(url) as uow:
            profile = uow.active_profile()
            assert profile is not None
            listed = uow.list_messages(
                filters=ResolvedFilters(),
                source_account_ids=frozenset({ACCOUNT}),
                profile=profile,
                sort=SortOrder.DATE_DESC,
                limit=10,
                keyset=None,
            )
            assert {item.resource_id for item in listed.items} == {E1, E2, E6}
            assert listed.total == 3

            hydrated = uow.hydrate(
                chunk_ids=(C1, C3, C5),
                source_account_ids=frozenset({ACCOUNT}),
                include_trash_spam=False,
            )
            assert set(hydrated) == {C1}


def test_get_email_returns_bounded_content_and_attachments() -> None:
    with _seed_environment() as pg:
        url = pg.get_connection_url()
        _seed(url)
        engine = create_engine(url)
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO content.extracted_contents "
                    "(id, resource_id, source_generation, content_kind, "
                    " attachment_id, normalised_text, raw_text, is_active, "
                    " created_at) VALUES "
                    "(:id, :resource, 1, 'email_body', NULL, :body, :body, true, "
                    " now())"
                ),
                {
                    "id": str(uuid.uuid4()),
                    "resource": str(E1),
                    "body": "invoice number 123",
                },
            )
            connection.execute(
                text(
                    "INSERT INTO content.attachments "
                    "(id, resource_id, source_generation, part_index, filename, "
                    " detected_mime, size_bytes, extraction_status) VALUES "
                    "(:id, :resource, 1, 0, 'invoice.pdf', 'application/pdf', "
                    " 1024, 'extracted')"
                ),
                {"id": str(uuid.uuid4()), "resource": str(E1)},
            )
        engine.dispose()

        with _uow(url) as uow:
            content = uow.get_email(
                resource_id=E1,
                source_account_ids=frozenset({ACCOUNT}),
                max_chars=10,
            )
            assert content is not None
            assert content.body_text == "invoice nu"
            assert content.truncated is True
            assert content.sender == "alice@example.test"
            assert content.attachments[0].filename == "invoice.pdf"
            assert content.attachments[0].extraction_status == "extracted"

            assert (
                uow.get_email(
                    resource_id=E3,
                    source_account_ids=frozenset({ACCOUNT}),
                    max_chars=100,
                )
                is None
            )
            assert (
                uow.get_email(
                    resource_id=E1,
                    source_account_ids=frozenset(),
                    max_chars=100,
                )
                is None
            )
