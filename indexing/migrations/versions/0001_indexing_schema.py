"""Create the per-user indexing schema.

Revision ID: 0001_indexing_schema
Revises:
Create Date: 2026-12-02

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy.halfvec import HALFVEC
from sqlalchemy.dialects import postgresql

revision: str = "0001_indexing_schema"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "indexing"
JSONB = postgresql.JSONB(astext_type=sa.Text())
ARRAY_TEXT = postgresql.ARRAY(sa.Text())


def upgrade() -> None:
    op.execute(f'CREATE SCHEMA IF NOT EXISTS "{SCHEMA}"')
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_search")

    op.create_table(
        "chunking_profiles",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("version", sa.Text(), nullable=False),
        sa.Column("resource_type", sa.Text(), nullable=False),
        sa.Column("configuration", JSONB, nullable=False),
        sa.Column("configuration_hash", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("configuration_hash"),
        schema=SCHEMA,
    )

    op.create_table(
        "embedding_profiles",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("model_name", sa.Text(), nullable=False),
        sa.Column("model_revision", sa.Text(), nullable=False),
        sa.Column("tokenizer_revision", sa.Text(), nullable=False),
        sa.Column("dimensions", sa.Integer(), nullable=False),
        sa.Column("dtype", sa.Text(), nullable=False),
        sa.Column("distance_metric", sa.Text(), nullable=False),
        sa.Column("normalization", sa.Text(), nullable=False),
        sa.Column("configuration", JSONB, nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('active', 'candidate', 'retired')",
            name="ck_embedding_profiles_status",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name", "model_revision"),
        schema=SCHEMA,
    )

    op.create_table(
        "chunks",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("resource_id", sa.Uuid(), nullable=False),
        sa.Column("resource_type", sa.Text(), nullable=False),
        sa.Column("source_account_id", sa.Uuid(), nullable=False),
        sa.Column("content_id", sa.Uuid(), nullable=False),
        sa.Column("source_generation", sa.BigInteger(), nullable=False),
        sa.Column("chunk_kind", sa.Text(), nullable=False),
        sa.Column("attachment_id", sa.Uuid(), nullable=True),
        sa.Column("chunking_profile_id", sa.Uuid(), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("text_for_index", sa.Text(), nullable=False),
        sa.Column("text_sha256", sa.Text(), nullable=False),
        sa.Column("token_count", sa.Integer(), nullable=False),
        sa.Column("language", sa.Text(), nullable=True),
        sa.Column("provenance", JSONB, nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("sender_handle", sa.Text(), nullable=False),
        sa.Column("recipient_handles", ARRAY_TEXT, nullable=False),
        sa.Column("participant_handles", ARRAY_TEXT, nullable=False),
        sa.Column("direction", sa.Text(), nullable=False),
        sa.Column("has_attachment", sa.Boolean(), nullable=False),
        sa.Column("is_trash_or_spam", sa.Boolean(), nullable=False),
        sa.Column("tags", ARRAY_TEXT, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "chunk_kind IN ('email_body', 'email_quote', 'attachment')",
            name="ck_chunks_kind",
        ),
        sa.CheckConstraint(
            "direction IN ('received', 'sent', 'self', 'unknown')",
            name="ck_chunks_direction",
        ),
        sa.ForeignKeyConstraint(
            ["chunking_profile_id"], [f"{SCHEMA}.chunking_profiles.id"]
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "content_id",
            "chunking_profile_id",
            "seq",
            name="uq_chunks_content_profile_seq",
        ),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_chunks_resource_generation",
        "chunks",
        ["resource_id", "source_generation"],
        schema=SCHEMA,
    )
    op.create_index(
        "ix_chunks_content_profile",
        "chunks",
        ["content_id", "chunking_profile_id"],
        schema=SCHEMA,
    )
    op.create_index(
        "ix_chunks_scope_time",
        "chunks",
        ["source_account_id", "sent_at"],
        schema=SCHEMA,
    )
    op.create_index("ix_chunks_sender", "chunks", ["sender_handle"], schema=SCHEMA)
    op.create_index(
        "ix_chunks_recipients",
        "chunks",
        ["recipient_handles"],
        schema=SCHEMA,
        postgresql_using="gin",
    )
    op.create_index(
        "ix_chunks_participants",
        "chunks",
        ["participant_handles"],
        schema=SCHEMA,
        postgresql_using="gin",
    )

    op.create_table(
        "embeddings",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("chunk_id", sa.Uuid(), nullable=False),
        sa.Column("embedding_profile_id", sa.Uuid(), nullable=False),
        sa.Column("vector", HALFVEC(1024), nullable=False),
        sa.Column("text_sha256", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["chunk_id"], [f"{SCHEMA}.chunks.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["embedding_profile_id"], [f"{SCHEMA}.embedding_profiles.id"]
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "chunk_id", "embedding_profile_id", name="uq_embeddings_chunk_profile"
        ),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_embeddings_profile_chunk",
        "embeddings",
        ["embedding_profile_id", "chunk_id"],
        schema=SCHEMA,
    )
    op.create_index(
        "ix_embeddings_hnsw",
        "embeddings",
        ["vector"],
        schema=SCHEMA,
        postgresql_using="hnsw",
        postgresql_ops={"vector": "halfvec_cosine_ops"},
        postgresql_with={"m": 16, "ef_construction": 64},
    )

    op.create_table(
        "resource_index_state",
        sa.Column("resource_id", sa.Uuid(), nullable=False),
        sa.Column("current_generation", sa.BigInteger(), nullable=False),
        sa.Column("current_content_id", sa.Uuid(), nullable=True),
        sa.Column("availability_status", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("resource_id"),
        schema=SCHEMA,
    )

    op.create_table(
        "indexing_runs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("resource_id", sa.Uuid(), nullable=False),
        sa.Column("content_id", sa.Uuid(), nullable=False),
        sa.Column("source_generation", sa.BigInteger(), nullable=False),
        sa.Column("chunk_kind", sa.Text(), nullable=False),
        sa.Column("attachment_id", sa.Uuid(), nullable=True),
        sa.Column("chunking_profile_id", sa.Uuid(), nullable=False),
        sa.Column("embedding_profile_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("chunk_count", sa.Integer(), nullable=False),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.Column("error_code", sa.Text(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('pending', 'processing', 'completed', 'failed', "
            "'stale', 'deleted')",
            name="ck_indexing_runs_status",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "resource_id",
            "content_id",
            "chunking_profile_id",
            "embedding_profile_id",
            name="uq_runs_resource_content_profiles",
        ),
        schema=SCHEMA,
    )
    op.create_index("ix_runs_resource", "indexing_runs", ["resource_id"], schema=SCHEMA)

    op.create_table(
        "active_profiles",
        sa.Column("resource_type", sa.Text(), nullable=False),
        sa.Column("chunking_profile_id", sa.Uuid(), nullable=False),
        sa.Column("embedding_profile_id", sa.Uuid(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("resource_type"),
        schema=SCHEMA,
    )

    op.create_table(
        "outbox_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("event_type", sa.Text(), nullable=False),
        sa.Column("aggregate_type", sa.Text(), nullable=False),
        sa.Column("aggregate_id", sa.Uuid(), nullable=False),
        sa.Column("aggregate_generation", sa.BigInteger(), nullable=True),
        sa.Column("payload", JSONB, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_indexing_outbox_pending",
        "outbox_events",
        ["created_at"],
        schema=SCHEMA,
        postgresql_where=sa.text("published_at IS NULL"),
    )

    # BM25 over the indexed text. Scope/time and array filters remain heap
    # filters in v1; scalar literal fields push down into the index.
    op.execute(
        "CREATE INDEX indexing_chunks_bm25 ON indexing.chunks USING bm25 ("
        "id, text_for_index, has_attachment, is_trash_or_spam, "
        "(sender_handle::pdb.literal), (direction::pdb.literal), "
        "(language::pdb.literal))"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS indexing.indexing_chunks_bm25")
    op.drop_index(
        "ix_indexing_outbox_pending",
        table_name="outbox_events",
        schema=SCHEMA,
        postgresql_where=sa.text("published_at IS NULL"),
    )
    op.drop_table("outbox_events", schema=SCHEMA)
    op.drop_table("active_profiles", schema=SCHEMA)
    op.drop_index("ix_runs_resource", table_name="indexing_runs", schema=SCHEMA)
    op.drop_table("indexing_runs", schema=SCHEMA)
    op.drop_table("resource_index_state", schema=SCHEMA)
    op.drop_index("ix_embeddings_hnsw", table_name="embeddings", schema=SCHEMA)
    op.drop_index("ix_embeddings_profile_chunk", table_name="embeddings", schema=SCHEMA)
    op.drop_table("embeddings", schema=SCHEMA)
    op.drop_index("ix_chunks_participants", table_name="chunks", schema=SCHEMA)
    op.drop_index("ix_chunks_recipients", table_name="chunks", schema=SCHEMA)
    op.drop_index("ix_chunks_sender", table_name="chunks", schema=SCHEMA)
    op.drop_index("ix_chunks_scope_time", table_name="chunks", schema=SCHEMA)
    op.drop_index("ix_chunks_content_profile", table_name="chunks", schema=SCHEMA)
    op.drop_index("ix_chunks_resource_generation", table_name="chunks", schema=SCHEMA)
    op.drop_table("chunks", schema=SCHEMA)
    op.drop_table("embedding_profiles", schema=SCHEMA)
    op.drop_table("chunking_profiles", schema=SCHEMA)
    op.execute(f'DROP SCHEMA IF EXISTS "{SCHEMA}" CASCADE')
