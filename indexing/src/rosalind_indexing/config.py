"""Service configuration (``ROSALIND_IDX_*``, optional local ``.env``)."""

from __future__ import annotations

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

_DEFAULT_TOKENIZER_PATH = (
    Path(__file__).resolve().parents[2] / "assets" / "bge-m3" / "tokenizer.json"
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="ROSALIND_IDX_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    log_level: str = "INFO"
    log_format: str = "console"

    metrics_enabled: bool = False
    metrics_port: int = 9103

    # Per-user data environments.
    database_admin_url: str = (
        "postgresql+psycopg://rosalind:rosalind@localhost:5432/postgres"
    )
    control_database_url: str = (
        "postgresql+psycopg://rosalind:rosalind@localhost:5432/rosalind_control"
    )
    environment_database_prefix: str = "rosalind_env_"
    database_credential_mode: str = "admin"
    secret_root: str = str(Path.home() / ".rosalind" / "secrets")

    # Temporal orchestrator (shared cluster; not the schema source of truth).
    temporal_address: str = "127.0.0.1:7233"
    temporal_namespace: str = "default"
    temporal_task_queue: str = "indexing"
    # Low-priority queue for reindex/activate/reconcile/backfills so they do
    # not starve normal new-email indexing.
    maintenance_task_queue: str = "maintenance"
    index_content_workflow_type: str = "IndexContentWorkflow"
    delete_indexed_resource_workflow_type: str = "DeleteIndexedResourceWorkflow"
    reindex_workflow_type: str = "ReindexWorkflow"
    activate_profiles_workflow_type: str = "ActivateProfilesWorkflow"
    reconcile_workflow_type: str = "ReconcileIndexingWorkflow"
    reprocess_workflow_type: str = "ReprocessEnvironmentWorkflow"
    outbox_batch_limit: int = 100
    outbox_max_attempts: int = 10
    outbox_retry_base_seconds: float = 5.0
    outbox_retry_max_seconds: float = 3600.0
    outbox_lease_seconds: float = 120.0

    # Chunking profile defaults. Versioned in the database; tune via evaluation.
    chunk_target_tokens: int = 400
    chunk_max_tokens: int = 480
    chunk_overlap_tokens: int = 50
    chunk_min_tail_tokens: int = 80
    chunk_max_chunks_per_attachment: int = 20
    chunk_include_signature: bool = True
    chunk_strategy_name: str = "email"
    chunk_strategy_version: str = "1"
    tokenizer_path: str = str(_DEFAULT_TOKENIZER_PATH)
    tokenizer_sha256: str | None = None

    # Embedding profile defaults (BGE-M3 dense, normalized, halfvec storage).
    embedding_enabled: bool = True
    embedding_profile_name: str = "bge_m3_v1"
    embedding_model_id: str = "BAAI/bge-m3"
    embedding_model_revision: str = ""
    embedding_dimensions: int = 1024
    embedding_dtype: str = "float16"
    embedding_metric: str = "cosine"
    embedder_backend: str = "flagembedding"
    embedder_url: str = ""
    embedder_device: str = "auto"
    embedder_use_fp16: bool = False
    embedder_batch_size: int = 8
    embedder_max_length: int = 512
    embed_batch_tokens: int = 4096


settings = Settings()
