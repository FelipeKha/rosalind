"""Resolve a user's data environment from the shared control registry.

Source Integration must resolve the target environment through the trusted
control-plane registry, never from an unverified event payload. The lookup and
active-status check are owned by the shared identity package; this adapter adds
the service-specific database URL and object/secret namespaces.
"""

from __future__ import annotations

import uuid

from rosalind_identity import (
    EnvironmentNotActiveError as SharedEnvironmentNotActive,
)
from rosalind_identity import EnvironmentNotFoundError as SharedEnvironmentNotFound
from rosalind_identity.adapters.outbound.control_postgres import (
    ControlEnvironmentRepository,
)
from rosalind_identity.ports import SecretProvider
from sqlalchemy.engine import Engine, make_url

from rosalind_source_integration.application.ports.environments import (
    DataEnvironment,
)
from rosalind_source_integration.config import settings


class EnvironmentNotFoundError(LookupError):
    """No environment registry entry exists for the requested id."""


class EnvironmentNotActiveError(RuntimeError):
    """The environment exists but is not active."""


class ControlEnvironmentResolver:
    def __init__(
        self,
        *,
        control_database_url: str,
        admin_database_url: str,
        object_prefix_template: str = settings.environment_object_prefix_template,
        secret_namespace_template: str = settings.secret_namespace_template,
        engine: Engine | None = None,
        credential_mode: str = "admin",
        service: str = "source_integration",
        secret_provider: SecretProvider | None = None,
    ) -> None:
        self._repository = ControlEnvironmentRepository(
            control_database_url=control_database_url,
            engine=engine,
        )
        self._admin_url = make_url(admin_database_url)
        self._object_prefix_template = object_prefix_template
        self._secret_namespace_template = secret_namespace_template
        self._credential_mode = credential_mode
        self._service = service
        self._secret_provider = secret_provider

    def resolve(self, environment_id: uuid.UUID) -> DataEnvironment:
        try:
            database_name = self._repository.resolve_active_database(environment_id)
        except SharedEnvironmentNotFound as exc:
            raise EnvironmentNotFoundError(str(environment_id)) from exc
        except SharedEnvironmentNotActive as exc:
            raise EnvironmentNotActiveError(str(environment_id)) from exc

        if self._credential_mode == "service":
            credential = self._repository.resolve_service_credential(
                environment_id, self._service
            )
            if credential is None or self._secret_provider is None:
                raise EnvironmentNotActiveError(
                    f"no {self._service} credential for {environment_id}"
                )
            password = self._secret_provider.get_secret(credential.secret_ref)
            database_url = self._admin_url.set(
                database=database_name,
                username=credential.role_name,
                password=password,
            ).render_as_string(hide_password=False)
        else:
            database_url = self._admin_url.set(database=database_name).render_as_string(
                hide_password=False
            )
        return DataEnvironment(
            id=environment_id,
            name=database_name,
            database_url=database_url,
            object_prefix=self._object_prefix_template.format(
                environment_id=environment_id
            ),
            secret_namespace=self._secret_namespace_template.format(
                environment_id=environment_id
            ),
        )
