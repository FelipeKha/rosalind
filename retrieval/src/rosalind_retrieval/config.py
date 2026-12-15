"""Service configuration (``ROSALIND_RET_*``, optional local ``.env``)."""

from __future__ import annotations

import uuid

from pydantic import field_validator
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

    # Internal (MCP -> retrieval) authentication. The MCP workload presents a
    # Keycloak workload token and a short-lived signed context assertion.
    internal_auth_enabled: bool = True
    internal_issuer: str = "rosalind-mcp"
    internal_audience: str = "rosalind-retrieval"
    internal_public_key_path: str = ""
    internal_leeway_seconds: int = 30
    internal_max_ttl_seconds: int = 120
    workload_audience: str = "rosalind-retrieval"
    enforce_connector_grant: bool = True

    # Control plane and per-user data environments.
    control_database_url: str = (
        "postgresql+psycopg://rosalind:rosalind@localhost:5432/rosalind_control"
    )
    database_admin_url: str = (
        "postgresql+psycopg://rosalind:rosalind@localhost:5432/postgres"
    )
    # ``admin`` substitutes the database name into the admin URL (local-dev
    # only). ``service`` resolves the per-environment ``retrieval`` role and
    # password from the control registry and secret store.
    database_credential_mode: str = "admin"
    database_host: str = "localhost"
    database_port: int = 5432
    database_sslmode: str = "prefer"
    secret_root: str = ""
    connect_timeout_seconds: int = 5
    statement_timeout_ms: int = 10000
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
    get_email_max_chars: int = 20000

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

    @field_validator("dev_account_id", mode="before")
    @classmethod
    def _empty_dev_account_is_none(cls, value: object) -> object:
        return None if value == "" else value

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
        if self.get_email_max_chars <= 0:
            raise ValueError("get_email_max_chars must be positive")
        if self.statement_timeout_ms <= 0:
            raise ValueError("statement_timeout_ms must be positive")
        if self.database_credential_mode not in ("admin", "service"):
            raise ValueError("database_credential_mode must be admin or service")
        if self.internal_auth_enabled and not self.internal_issuer:
            raise ValueError("internal_issuer must be set")
        if self.internal_auth_enabled and not self.internal_audience:
            raise ValueError("internal_audience must be set")


settings = Settings()
