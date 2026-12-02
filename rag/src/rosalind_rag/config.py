"""Service configuration (``ROSALIND_RAG_*``, optional local ``.env``)."""

from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="ROSALIND_RAG_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    log_level: str = "INFO"
    log_format: str = "console"

    # Authentication is delegated to Keycloak. Disabling it is local-dev only.
    auth_enabled: bool = True
    enforce_scopes: bool = False
    keycloak_url: str = "http://host.docker.internal:8080"
    keycloak_realm: str = "rosalind"
    keycloak_audience: str = "rosalind"

    # Retrieval service. The caller's bearer token is forwarded.
    retrieval_url: str = "http://127.0.0.1:8002"
    retrieval_timeout_seconds: float = 60.0

    # Context and answer budgets.
    max_context_tokens: int = 6000
    max_limit: int = 25
    max_query_chars: int = 2000

    # Local LLM (OpenAI-compatible endpoint; Ollama by default).
    llm_base_url: str = "http://127.0.0.1:11434/v1"
    llm_model: str = "llama3.1"
    llm_api_key: str = "ollama"
    llm_timeout_seconds: float = 120.0
    llm_max_tokens: int = 1024
    llm_temperature: float = 0.0

    rag_service_version: str = "rag/1"


settings = Settings()
