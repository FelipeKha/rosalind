"""MCP connector configuration (``ROSALIND_MCP_*``)."""

from __future__ import annotations

import uuid

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="ROSALIND_MCP_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    log_level: str = "INFO"
    log_format: str = "console"

    host: str = "127.0.0.1"
    port: int = 8004
    public_url: str = "https://mcp.rosalind.test"

    # MCP resource / Keycloak.
    auth_enabled: bool = True
    keycloak_url: str = "https://auth.rosalind.test"
    keycloak_realm: str = "rosalind"
    keycloak_audience: str = "https://mcp.rosalind.test/"
    enforce_scopes: bool = False
    dev_account_id: uuid.UUID | None = None

    # Control registry (accounts + connector grants).
    control_database_url: str = (
        "postgresql+psycopg://rosalind:rosalind@localhost:5432/rosalind_control"
    )

    # Internal retrieval API.
    retrieval_url: str = "http://127.0.0.1:8002"
    retrieval_timeout_seconds: float = 60.0

    # Workload identity for MCP -> retrieval.
    workload_issuer: str = "https://auth.rosalind.test/realms/rosalind"
    workload_client_id: str = "rosalind-mcp-workload"
    workload_client_secret: str = ""
    workload_scope: str = "retrieval:internal"

    # Signed internal context.
    internal_issuer: str = "rosalind-mcp"
    internal_audience: str = "rosalind-retrieval"
    internal_private_key_path: str = ""
    internal_ttl_seconds: int = 60

    mcp_service_version: str = "mcp/1"

    @field_validator("dev_account_id", mode="before")
    @classmethod
    def _empty_dev_account_is_none(cls, value: object) -> object:
        return None if value == "" else value

    @property
    def keycloak_issuer(self) -> str:
        return f"{self.keycloak_url.rstrip('/')}/realms/{self.keycloak_realm}"

    def validate_settings(self) -> None:
        if self.port <= 0:
            raise ValueError("port must be positive")
        if self.auth_enabled and not self.keycloak_audience:
            raise ValueError("keycloak_audience must be set")
        if self.internal_ttl_seconds <= 0:
            raise ValueError("internal_ttl_seconds must be positive")
        if self.auth_enabled and not self.internal_private_key_path:
            raise ValueError("internal_private_key_path is required")


settings = Settings()
