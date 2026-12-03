"""Service configuration (``ROSALIND_RET_*``, optional local ``.env``)."""

from __future__ import annotations

import uuid

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="ROSALIND_RET_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    log_level: str = "INFO"
    log_format: str = "console"

    # Authentication is delegated to Keycloak. Disabling it is local-dev only.
    auth_enabled: bool = True
    enforce_scopes: bool = False
    dev_account_id: uuid.UUID | None = None
    keycloak_url: str = "http://host.docker.internal:8080"
    keycloak_realm: str = "rosalind"
    keycloak_audience: str = "rosalind"

    # Control plane and per-user data environments.
    control_database_url: str = (
        "postgresql+psycopg://rosalind:rosalind@localhost:5432/rosalind_control"
    )
    database_admin_url: str = (
        "postgresql+psycopg://rosalind:rosalind@localhost:5432/postgres"
    )
    default_timezone: str = "UTC"

    # Retrieval budgets. Configuration, never agent input.
    max_limit: int = 25
    lexical_k: int = 40
    semantic_k: int = 40
    fused_k: int = 30
    window_k: int = 25
    rrf_k: int = 60
    lexical_weight: float = 1.0
    semantic_weight: float = 1.0
    max_chunks_per_item: int = 2
    snippet_max_chars: int = 800
    max_query_chars: int = 2000

    # Optional cross-encoder reranking. Empty ``reranker`` disables it.
    reranker: str = ""
    reranker_backend: str = "flagembedding"
    reranker_model: str = "BAAI/bge-reranker-v2-m3"
    reranker_url: str = ""
    reranker_device: str = "auto"
    reranker_use_fp16: bool = False
    reranker_max_length: int = 512
    reranker_batch_size: int = 32
    rerank_k: int = 30
    rerank_max_input_tokens: int = 512

    # Query embedding. Must match the active indexing profile.
    embedding_model_id: str = "BAAI/bge-m3"
    embedding_dimensions: int = 1024
    embedder_backend: str = "flagembedding"
    embedder_url: str = ""
    embedder_device: str = "auto"
    embedder_use_fp16: bool = False
    embedder_batch_size: int = 8
    embedder_max_length: int = 512

    # Bounded per-environment connection pools.
    engine_pool_size: int = 5
    engine_max_overflow: int = 2
    engine_max_environments: int = 32

    retrieval_service_version: str = "retrieval/1"

    def validate_budgets(self) -> None:
        if self.max_limit < 1:
            raise ValueError("max_limit must be positive")
        if self.window_k > self.fused_k:
            raise ValueError("window_k cannot exceed fused_k")
        if self.fused_k > self.lexical_k + self.semantic_k:
            raise ValueError("fused_k cannot exceed the candidate budgets combined")
        if self.embedding_dimensions <= 0:
            raise ValueError("embedding_dimensions must be positive")
        if self.reranker and self.rerank_k < self.window_k:
            raise ValueError("rerank_k cannot be smaller than window_k")
        if self.reranker and self.rerank_max_input_tokens <= 0:
            raise ValueError("rerank_max_input_tokens must be positive")


settings = Settings()
