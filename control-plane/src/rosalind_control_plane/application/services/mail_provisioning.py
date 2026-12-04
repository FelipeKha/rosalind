"""Provision and manage a user's isolated mail environment.

The service is the single use case shared by the CLI and Temporal activities.
It coordinates the registry, persistence, runtime and Stalwart configurator
through ports and keeps lifecycle transitions in the domain layer.
"""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime

from rosalind_control_plane.application.ports.mail_environments import (
    MailEnvironmentRegistry,
    ProvisioningDetails,
)
from rosalind_control_plane.application.ports.mail_persistence import (
    MailPersistence,
    MailPersistenceProvisioner,
)
from rosalind_control_plane.application.ports.mail_runtime import (
    OneShotSpec,
    RuntimeProvisioner,
    RuntimeSpec,
)
from rosalind_control_plane.application.ports.stalwart import (
    StalwartConfigurator,
    StalwartIdentity,
)
from rosalind_control_plane.domain.mail import (
    MailEnvironment,
    MailEnvironmentStatus,
    validate_transition,
)

__all__ = [
    "MailProvisioningError",
    "MailProvisioningRequest",
    "MailProvisioningService",
]

logger = logging.getLogger("rosalind.control_plane.mail_provisioning")


@dataclass(frozen=True, slots=True)
class MailProvisioningRequest:
    account_id: uuid.UUID
    operation_id: str
    identity: StalwartIdentity


class MailProvisioningError(RuntimeError):
    """A mail environment could not reach a consistent lifecycle state."""


class _Names:
    def __init__(self, prefix: str, environment_id: uuid.UUID) -> None:
        base = f"{prefix}-{environment_id.hex}"
        self.network = f"{base}-net"
        self.volume = f"{base}-data"
        self.recovery = f"{base}-recovery"
        self.container = base
        self.cli = f"{base}-provision"


class MailProvisioningService:
    def __init__(
        self,
        *,
        registry: MailEnvironmentRegistry,
        persistence: MailPersistenceProvisioner,
        runtime: RuntimeProvisioner,
        configurator: StalwartConfigurator,
        image: str,
        cli_image: str,
        container_prefix: str = "rosalind-mail",
        gateway_container: str = "rosalind-jmap-gateway",
        memory_limit: str | None = None,
        nano_cpus: int | None = None,
        readiness_timeout_seconds: float = 60.0,
        readiness_poll_seconds: float = 1.0,
        oneshot_timeout_seconds: float = 120.0,
        ca_bundle_path: str | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._registry = registry
        self._persistence = persistence
        self._runtime = runtime
        self._configurator = configurator
        self._image = image
        self._cli_image = cli_image
        self._prefix = container_prefix
        self._gateway_container = gateway_container
        self._memory_limit = memory_limit
        self._nano_cpus = nano_cpus
        self._readiness_timeout = readiness_timeout_seconds
        self._readiness_poll = readiness_poll_seconds
        self._oneshot_timeout = oneshot_timeout_seconds
        self._ca_bundle_path = ca_bundle_path
        self._clock = clock
        self._sleep = sleep

    def ensure_route(self, environment: MailEnvironment) -> None:
        """Re-assert the gateway attachment for a ready environment."""
        if environment.status is not MailEnvironmentStatus.READY:
            return
        names = _Names(self._prefix, environment.environment_id)
        self._runtime.ensure_network(names.network)
        self._runtime.connect_network(self._gateway_container, names.network)

    def reconnect_ready_routes(self) -> int:
        """Reattach the gateway to every ready environment network."""
        reconnected = 0
        for environment in self._registry.list_ready():
            try:
                self.ensure_route(environment)
                reconnected += 1
            except Exception as exc:
                logger.warning(
                    "mail_route_reconnect_failed",
                    extra={
                        "environment_id": str(environment.environment_id),
                        "error": type(exc).__name__,
                    },
                )
        return reconnected

    def provision(self, request: MailProvisioningRequest) -> MailEnvironment:
        environment = self._registry.create(
            account_id=request.account_id,
            provisioning_operation_id=request.operation_id,
        )
        names = _Names(self._prefix, environment.environment_id)
        if environment.status is MailEnvironmentStatus.READY:
            # Re-assert routing: a gateway restart/redeploy drops its dynamic
            # network attachments even though the environment stays ready.
            self.ensure_route(environment)
            return environment
        if environment.status is not MailEnvironmentStatus.PROVISIONING:
            validate_transition(environment.status, MailEnvironmentStatus.PROVISIONING)
            self._registry.update_status(
                environment.environment_id, MailEnvironmentStatus.PROVISIONING
            )

        labels = {
            "rosalind.environment": str(environment.environment_id),
            "rosalind.account": str(environment.account_id),
        }
        try:
            self._runtime.ensure_network(names.network)
            self._runtime.connect_network(self._gateway_container, names.network)
            self._runtime.ensure_volume(names.volume)
            persistence = self._persistence.provision(
                environment_id=environment.environment_id
            )
            plan = self._configurator.render(
                environment_id=environment.environment_id,
                persistence=persistence,
                identity=request.identity,
                recovery_endpoint=f"http://{names.recovery}:8080",
            )
            recovery = self._runtime.ensure_container(
                self._spec(
                    environment,
                    names,
                    plan.config_path,
                    plan.recovery_environment,
                    labels,
                    container_name=names.recovery,
                )
            )
            self._runtime.start(recovery.runtime_ref)
            self._wait_ready(recovery.runtime_ref)

            exit_code = self._runtime.run_oneshot(
                OneShotSpec(
                    image=self._cli_image,
                    command=(
                        "apply",
                        "--file",
                        "/plans/plan.ndjson",
                        "--json",
                        "--quiet",
                    ),
                    environment=plan.cli_environment,
                    network_name=names.network,
                    mounts={
                        plan.plan_path: {
                            "bind": "/plans/plan.ndjson",
                            "mode": "ro",
                        }
                    },
                    name=names.cli,
                    labels=labels,
                    timeout_seconds=self._oneshot_timeout,
                )
            )
            if exit_code != 0:
                raise MailProvisioningError(
                    f"Stalwart provisioning plan exited with {exit_code}"
                )

            self._runtime.stop(recovery.runtime_ref)
            self._runtime.remove(recovery.runtime_ref)
            handle = self._runtime.ensure_container(
                self._spec(
                    environment,
                    names,
                    plan.config_path,
                    plan.container_environment,
                    labels,
                    container_name=names.container,
                )
            )
            self._runtime.start(handle.runtime_ref)
            self._wait_ready(handle.runtime_ref)

            self._registry.update_details(
                environment.environment_id,
                ProvisioningDetails(
                    runtime_ref=handle.runtime_ref,
                    private_endpoint=handle.private_endpoint,
                    volume_ref=names.volume,
                    postgres_cluster_id=persistence.postgres_cluster_id,
                    database_name=persistence.database_name,
                    database_secret_ref=persistence.database_secret_ref,
                    s3_bucket=persistence.s3_bucket,
                    s3_secret_ref=persistence.s3_secret_ref,
                    object_prefix=persistence.object_prefix,
                    config_ref=plan.config_ref,
                ),
            )
            self._registry.record_readiness(
                environment.environment_id, ok=True, at=datetime.now(UTC)
            )
            self._registry.update_status(
                environment.environment_id, MailEnvironmentStatus.READY
            )
        except Exception as exc:
            self._registry.record_readiness(
                environment.environment_id, ok=False, at=datetime.now(UTC)
            )
            self._registry.update_status(
                environment.environment_id,
                MailEnvironmentStatus.FAILED,
                failure_code=type(exc).__name__,
                failure_message=str(exc)[:500],
            )
            raise MailProvisioningError(
                f"mail environment {environment.environment_id} failed: {exc}"
            ) from exc

        return self._registry.get(environment.environment_id)

    def suspend(self, environment_id: uuid.UUID) -> MailEnvironment:
        environment = self._registry.get(environment_id)
        if environment.status is MailEnvironmentStatus.SUSPENDED:
            return environment
        validate_transition(environment.status, MailEnvironmentStatus.SUSPENDED)
        if environment.runtime_ref is not None:
            self._runtime.stop(environment.runtime_ref)
        self._registry.update_status(environment_id, MailEnvironmentStatus.SUSPENDED)
        return self._registry.get(environment_id)

    def resume(self, environment_id: uuid.UUID) -> MailEnvironment:
        environment = self._registry.get(environment_id)
        if environment.status is MailEnvironmentStatus.READY:
            return environment
        validate_transition(environment.status, MailEnvironmentStatus.READY)
        if environment.runtime_ref is None or environment.private_endpoint is None:
            raise MailProvisioningError(
                f"environment {environment_id} has no runtime to resume"
            )
        try:
            self._runtime.start(environment.runtime_ref)
            self._wait_ready(environment.runtime_ref)
        except Exception as exc:
            self._registry.update_status(
                environment_id,
                MailEnvironmentStatus.FAILED,
                failure_code=type(exc).__name__,
                failure_message=str(exc)[:500],
            )
            raise MailProvisioningError(
                f"mail environment {environment_id} failed to resume: {exc}"
            ) from exc
        self._registry.record_readiness(environment_id, ok=True, at=datetime.now(UTC))
        self._registry.update_status(environment_id, MailEnvironmentStatus.READY)
        return self._registry.get(environment_id)

    def delete(
        self, environment_id: uuid.UUID, *, purge_data: bool = False
    ) -> MailEnvironment:
        environment = self._registry.get(environment_id)
        if environment.status is MailEnvironmentStatus.DELETED:
            return environment
        if environment.status is not MailEnvironmentStatus.DELETING:
            validate_transition(environment.status, MailEnvironmentStatus.DELETING)
            self._registry.update_status(environment_id, MailEnvironmentStatus.DELETING)

        names = _Names(self._prefix, environment.environment_id)
        if environment.runtime_ref is not None:
            self._runtime.stop(environment.runtime_ref)
            self._runtime.remove(environment.runtime_ref)
        self._runtime.disconnect_network(self._gateway_container, names.network)
        self._runtime.remove_network(names.network)
        if purge_data:
            persistence = _persistence_of(environment)
            self._persistence.deprovision(
                environment_id=environment.environment_id,
                persistence=persistence,
            )
            self._runtime.remove_volume(names.volume)
        self._registry.update_status(environment_id, MailEnvironmentStatus.DELETED)
        return self._registry.get(environment_id)

    def _spec(
        self,
        environment: MailEnvironment,
        names: _Names,
        config_path: str,
        container_environment: Mapping[str, str],
        labels: dict[str, str],
        *,
        container_name: str,
    ) -> RuntimeSpec:
        container_env = dict(container_environment)
        mounts: dict[str, dict[str, str]] = {}
        if self._ca_bundle_path:
            container_env["SSL_CERT_FILE"] = "/certs/rootCA.pem"
            mounts[self._ca_bundle_path] = {
                "bind": "/certs/rootCA.pem",
                "mode": "ro",
            }
        return RuntimeSpec(
            environment_id=environment.environment_id,
            container_name=container_name,
            volume_name=names.volume,
            network_name=names.network,
            image=self._image,
            config_path=config_path,
            environment=container_env,
            labels=labels,
            mounts=mounts,
            memory_limit=self._memory_limit,
            nano_cpus=self._nano_cpus,
        )

    def _wait_ready(self, runtime_ref: str) -> None:
        deadline = self._clock() + self._readiness_timeout
        while True:
            if self._runtime.status(runtime_ref).healthy:
                return
            if self._clock() >= deadline:
                raise MailProvisioningError(
                    f"container {runtime_ref} did not become healthy"
                )
            self._sleep(self._readiness_poll)


def _persistence_of(environment: MailEnvironment) -> MailPersistence:
    missing = [
        name
        for name, value in (
            ("postgres_cluster_id", environment.postgres_cluster_id),
            ("database_name", environment.database_name),
            ("database_secret_ref", environment.database_secret_ref),
            ("s3_bucket", environment.s3_bucket),
            ("s3_secret_ref", environment.s3_secret_ref),
            ("object_prefix", environment.object_prefix),
        )
        if value is None
    ]
    if missing:
        raise MailProvisioningError(
            "cannot purge environment without persistence metadata: "
            + ", ".join(missing)
        )
    return MailPersistence(
        postgres_cluster_id=str(environment.postgres_cluster_id),
        database_name=str(environment.database_name),
        database_secret_ref=str(environment.database_secret_ref),
        s3_bucket=str(environment.s3_bucket),
        s3_secret_ref=str(environment.s3_secret_ref),
        object_prefix=str(environment.object_prefix),
    )
