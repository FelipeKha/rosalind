"""Resolve an account to its active, credential-scoped data environment.

The environment lookup and connector-grant checks are owned by the shared
identity package; this adapter turns the resolved locator into a service-specific
database URL. In ``service`` mode it resolves the per-environment ``retrieval``
login role and reads its password from the secret store server-side. Credentials
are never returned to clients.
"""

from __future__ import annotations

import hashlib
import uuid
from pathlib import Path
from typing import Protocol

from rosalind_identity import EnvironmentNotFoundError as SharedEnvironmentNotFound
from rosalind_identity.adapters.outbound.control_postgres import (
    ControlEnvironmentRepository,
)
from rosalind_identity.adapters.outbound.secrets.file import FileSecretProvider
from rosalind_identity.domain.models import ResolvedEnvironment, ServiceCredential
from sqlalchemy.engine import URL, Engine, make_url

from rosalind_retrieval.application.ports import DataEnvironment

__all__ = [
    "ControlEnvironmentResolver",
    "EnvironmentCredentialError",
    "EnvironmentNotFoundError",
]

_DRIVER = "postgresql+psycopg"


class EnvironmentNotFoundError(LookupError):
    """No active environment is registered for the account."""


class EnvironmentCredentialError(LookupError):
    """The environment exists but its retrieval credential is unavailable."""


class SecretReader(Protocol):
    def get_secret(self, reference: str) -> str: ...


class EnvironmentRepository(Protocol):
    def resolve_for_account(self, account_id: uuid.UUID) -> ResolvedEnvironment: ...

    def resolve_service_credential(
        self, environment_id: uuid.UUID, service: str
    ) -> ServiceCredential | None: ...


class ControlEnvironmentResolver:
    def __init__(
        self,
        *,
        control_database_url: str,
        database_admin_url: str,
        database_credential_mode: str = "admin",
        database_host: str | None = None,
        database_port: int = 5432,
        database_sslmode: str = "prefer",
        secret_root: str = "",
        connect_timeout_seconds: int = 5,
        engine: Engine | None = None,
        repository: EnvironmentRepository | None = None,
        secret_provider: SecretReader | None = None,
    ) -> None:
        if database_credential_mode not in ("admin", "service"):
            raise ValueError("database_credential_mode must be admin or service")
        self._repository = repository or ControlEnvironmentRepository(
            control_database_url=control_database_url,
            engine=engine,
        )
        self._admin_url = make_url(database_admin_url)
        self._mode = database_credential_mode
        self._host = database_host or self._admin_url.host or "localhost"
        self._port = database_port
        self._sslmode = database_sslmode
        self._connect_timeout = connect_timeout_seconds
        self._secrets = secret_provider
        if self._secrets is None and secret_root:
            self._secrets = FileSecretProvider(Path(secret_root))

    def resolve(self, account_id: uuid.UUID) -> DataEnvironment:
        try:
            environment = self._repository.resolve_for_account(account_id)
        except SharedEnvironmentNotFound as exc:
            raise EnvironmentNotFoundError(str(account_id)) from exc

        if self._mode == "service":
            return self._service_environment(environment)
        return DataEnvironment(
            id=environment.environment_id,
            database_url=self._admin_url.set(
                database=environment.database_locator,
                query=self._connection_query(),
            ).render_as_string(hide_password=False),
            credential_version="admin",
        )

    def _service_environment(self, environment: ResolvedEnvironment) -> DataEnvironment:
        credential = self._repository.resolve_service_credential(
            environment.environment_id, "retrieval"
        )
        if credential is None:
            raise EnvironmentCredentialError(
                f"no retrieval role provisioned for {environment.environment_id}"
            )
        if self._secrets is None:
            raise EnvironmentCredentialError("no secret provider configured")
        try:
            password = self._secrets.get_secret(credential.secret_ref)
        except (KeyError, OSError) as exc:
            raise EnvironmentCredentialError(
                f"retrieval credential unavailable for {environment.environment_id}"
            ) from exc

        url = URL.create(
            drivername=_DRIVER,
            username=credential.role_name,
            password=password,
            host=self._host,
            port=self._port,
            database=environment.database_locator,
            query=self._connection_query(),
        )
        version = hashlib.sha256(
            f"{credential.secret_ref}\0{password}".encode()
        ).hexdigest()[:16]
        return DataEnvironment(
            id=environment.environment_id,
            database_url=url.render_as_string(hide_password=False),
            credential_version=f"{credential.role_name}:{version}",
        )

    def _connection_query(self) -> dict[str, str]:
        return {
            "sslmode": self._sslmode,
            "connect_timeout": str(self._connect_timeout),
        }
