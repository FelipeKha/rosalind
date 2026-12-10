"""Gateway configuration.

The gateway validates bearer tokens for one trusted issuer/audience and routes
to the account's ready mail environment. There is deliberately no auth-off mode:
an unauthenticated gateway would defeat tenant isolation.
"""

from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="ROSALIND_JMAP_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    issuer: str = "https://auth.rosalind.test/realms/rosalind"
    audience: str = "stalwart-mail"
    jwks_url: str | None = None
    control_database_url: str = (
        "postgresql+psycopg://rosalind:rosalind@localhost:5432/rosalind_control"
    )
    # Browser-facing base URL used to rewrite JMAP session URLs.
    public_url: str = "https://jmap.rosalind.test"
    allowed_origins: str = "https://mail.rosalind.test"
    request_timeout_seconds: float = 30.0
    max_body_bytes: int = 25_000_000
    host: str = "127.0.0.1"
    port: int = 8088
    log_level: str = "INFO"

    # Internal, mTLS-only listener for server-side source integration. It
    # accepts HTTP Basic app passwords only and is never published publicly.
    internal_host: str = "0.0.0.0"
    internal_port: int = 8089
    internal_public_url: str = "https://jmap-internal.rosalind.test"
    internal_tls_cert: str | None = None
    internal_tls_key: str | None = None
    internal_tls_ca: str | None = None
    internal_require_client_cert: bool = True

    @property
    def origins(self) -> list[str]:
        return [
            part.strip() for part in self.allowed_origins.split(",") if part.strip()
        ]


settings = Settings()
