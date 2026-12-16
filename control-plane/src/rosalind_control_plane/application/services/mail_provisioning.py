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
from rosalind_control_plane.application.ports.mail_pki import (
    MailCertificateAuthority,
)
from rosalind_control_plane.application.ports.mail_relay import (
    MailRelayCredentialStore,
)
from rosalind_control_plane.application.ports.mail_runtime import (
    OneShotSpec,
    RuntimeProvisioner,
    RuntimeSpec,
    RuntimeStatus,
)
from rosalind_control_plane.application.ports.source_credentials import (
    SourceCredentialProvisioner,
    SourceCredentialProvisionSpec,
)
from rosalind_control_plane.application.ports.stalwart import (
    StalwartConfigurator,
    StalwartIdentity,
    StalwartPlan,
    StalwartRelay,
    StalwartTlsMaterial,
)
from rosalind_control_plane.domain.mail import (
    CURRENT_MAIL_CONFIG_VERSION,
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
        self.lmtp_probe = f"{base}-lmtp-probe"


class MailProvisioningService:
    def __init__(
        self,
        *,
        registry: MailEnvironmentRegistry,
        persistence: MailPersistenceProvisioner,
        runtime: RuntimeProvisioner,
        configurator: StalwartConfigurator,
        pki: MailCertificateAuthority,
        relay_credentials: MailRelayCredentialStore,
        image: str,
        cli_image: str,
        container_prefix: str = "rosalind-mail",
        gateway_container: str = "rosalind-jmap-gateway",
        edge_network: str = "rosalind-mail-edge",
        lmtp_port: int = 24,
        egress_host: str = "postfix-egress",
        egress_port: int = 587,
        ingress_certificate_name: str = "postfix-ingress",
        probe_image: str = "python:3.14-slim",
        memory_limit: str | None = None,
        nano_cpus: int | None = None,
        readiness_timeout_seconds: float = 60.0,
        readiness_poll_seconds: float = 1.0,
        oneshot_timeout_seconds: float = 120.0,
        ca_bundle_path: str | None = None,
        source_credentials: SourceCredentialProvisioner | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._registry = registry
        self._persistence = persistence
        self._runtime = runtime
        self._configurator = configurator
        self._pki = pki
        self._relay_credentials = relay_credentials
        self._image = image
        self._cli_image = cli_image
        self._prefix = container_prefix
        self._gateway_container = gateway_container
        self._edge_network = edge_network
        self._lmtp_port = lmtp_port
        self._egress_host = egress_host
        self._egress_port = egress_port
        self._ingress_certificate_name = ingress_certificate_name
        self._probe_image = probe_image
        self._memory_limit = memory_limit
        self._nano_cpus = nano_cpus
        self._readiness_timeout = readiness_timeout_seconds
        self._readiness_poll = readiness_poll_seconds
        self._oneshot_timeout = oneshot_timeout_seconds
        self._ca_bundle_path = ca_bundle_path
        self._source_credentials = source_credentials
        self._clock = clock
        self._sleep = sleep

    def ensure_route(self, environment: MailEnvironment) -> None:
        """Re-assert edge attachments for a ready environment."""
        if environment.status is not MailEnvironmentStatus.READY:
            return
        names = _Names(self._prefix, environment.environment_id)
        self._runtime.ensure_network(names.network)
        self._runtime.ensure_network(self._edge_network)
        self._runtime.connect_network(self._gateway_container, names.network)
        if environment.runtime_ref is not None:
            self._runtime.connect_network(environment.runtime_ref, self._edge_network)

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

        labels = self._labels(environment)
        self._remove_containers(names)
        try:
            self._apply(environment, request.identity, names, labels)
        except Exception as exc:
            self._mark_failed(environment, exc)
            raise MailProvisioningError(
                f"mail environment {environment.environment_id} failed: {exc}"
            ) from exc

        return self._registry.get(environment.environment_id)

    def upgrade(
        self, environment_id: uuid.UUID, identity: StalwartIdentity
    ) -> MailEnvironment:
        """Re-provision a ready environment whose config predates the SMTP edge.

        The data volume and persistence are preserved; only the container is
        recreated so the new LMTP listener and smarthost route take effect.
        Mail queues at ingress while the instance is briefly unavailable.
        """
        environment = self._registry.get(environment_id)
        if environment.status is not MailEnvironmentStatus.READY:
            raise MailProvisioningError(
                f"environment {environment_id} is not ready to upgrade"
            )
        if environment.config_version >= CURRENT_MAIL_CONFIG_VERSION:
            return environment
        names = _Names(self._prefix, environment.environment_id)
        labels = self._labels(environment)
        try:
            self._remove_containers(names)
            self._apply(environment, identity, names, labels)
        except Exception as exc:
            self._mark_failed(environment, exc)
            raise MailProvisioningError(
                f"mail environment {environment_id} upgrade failed: {exc}"
            ) from exc
        return self._registry.get(environment.environment_id)

    def _remove_containers(self, names: _Names) -> None:
        """Remove deterministic containers so a retry/upgrade starts clean."""
        for reference in (
            names.container,
            names.recovery,
            names.cli,
            names.lmtp_probe,
        ):
            self._runtime.remove(reference)

    @staticmethod
    def _labels(environment: MailEnvironment) -> dict[str, str]:
        return {
            "rosalind.environment": str(environment.environment_id),
            "rosalind.account": str(environment.account_id),
        }

    def _apply(
        self,
        environment: MailEnvironment,
        identity: StalwartIdentity,
        names: _Names,
        labels: dict[str, str],
    ) -> None:
        self._runtime.ensure_network(names.network)
        self._runtime.ensure_network(self._edge_network)
        self._runtime.connect_network(self._gateway_container, names.network)
        self._runtime.ensure_volume(names.volume)
        persistence = self._persistence.provision(
            environment_id=environment.environment_id
        )
        certificate = self._pki.ensure_server_certificate(
            environment_id=environment.environment_id,
            common_name=names.container,
        )
        relay = self._relay_credentials.ensure(
            environment_id=environment.environment_id
        )
        plan = self._configurator.render(
            environment_id=environment.environment_id,
            persistence=persistence,
            identity=identity,
            recovery_endpoint=f"http://{names.recovery}:8080",
            tls=StalwartTlsMaterial(
                certificate_path=certificate.certificate_path,
                private_key_path=certificate.private_key_path,
                client_ca_path=self._pki.ca_certificate_path(),
            ),
            relay=StalwartRelay(
                host=self._egress_host,
                port=self._egress_port,
                username=relay.username,
                password=relay.password,
            ),
        )
        recovery = self._runtime.ensure_container(
            self._spec(
                environment,
                names,
                plan.config_path,
                plan.recovery_environment,
                labels,
                container_name=names.recovery,
                extra_mounts=plan.mounts,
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
                extra_mounts=plan.mounts,
            )
        )
        self._runtime.start(handle.runtime_ref)
        self._runtime.connect_network(handle.runtime_ref, self._edge_network)
        self._wait_ready(handle.runtime_ref)
        self._probe_lmtp(names, labels)

        self._registry.update_details(
            environment.environment_id,
            ProvisioningDetails(
                runtime_ref=handle.runtime_ref,
                private_endpoint=handle.private_endpoint,
                lmtp_host=names.container,
                lmtp_port=self._lmtp_port,
                volume_ref=names.volume,
                postgres_cluster_id=persistence.postgres_cluster_id,
                database_name=persistence.database_name,
                database_secret_ref=persistence.database_secret_ref,
                s3_bucket=persistence.s3_bucket,
                s3_secret_ref=persistence.s3_secret_ref,
                object_prefix=persistence.object_prefix,
                config_ref=plan.config_ref,
                config_version=CURRENT_MAIL_CONFIG_VERSION,
            ),
        )
        self._registry.record_readiness(
            environment.environment_id, ok=True, at=datetime.now(UTC)
        )
        self._registry.update_status(
            environment.environment_id, MailEnvironmentStatus.READY
        )

    def ensure_source_credentials(
        self,
        environment_id: uuid.UUID,
        data_environment_id: uuid.UUID,
        identity: StalwartIdentity,
    ) -> None:
        """Ensure the JMAP app password for an existing environment.

        Stalwart's permanent admin is OIDC-only; the ``admin`` account has no
        password in normal mode. App-password management is therefore performed
        against a short-lived recovery-mode container using the recovery admin
        credential, without stopping or replacing the normal mail container.
        """
        if self._source_credentials is None:
            return
        environment = self._registry.get(environment_id)
        if environment.status not in (
            MailEnvironmentStatus.READY,
            MailEnvironmentStatus.FAILED,
        ):
            raise MailProvisioningError(
                f"mail environment {environment_id} is {environment.status.value} "
                "and cannot provision source credentials"
            )
        names = _Names(self._prefix, environment.environment_id)
        labels = self._labels(environment)
        persistence = self._persistence.provision(
            environment_id=environment.environment_id
        )
        certificate = self._pki.ensure_server_certificate(
            environment_id=environment.environment_id,
            common_name=names.container,
        )
        relay = self._relay_credentials.ensure(
            environment_id=environment.environment_id
        )
        plan = self._configurator.render(
            environment_id=environment.environment_id,
            persistence=persistence,
            identity=identity,
            recovery_endpoint=f"http://{names.recovery}:8080",
            tls=StalwartTlsMaterial(
                certificate_path=certificate.certificate_path,
                private_key_path=certificate.private_key_path,
                client_ca_path=self._pki.ca_certificate_path(),
            ),
            relay=StalwartRelay(
                host=self._egress_host,
                port=self._egress_port,
                username=relay.username,
                password=relay.password,
            ),
        )
        recovery_volume = f"{names.recovery}-data"
        self._runtime.ensure_network(names.network)
        self._runtime.ensure_volume(recovery_volume)
        try:
            recovery = self._runtime.ensure_container(
                self._spec(
                    environment,
                    names,
                    plan.config_path,
                    plan.recovery_environment,
                    labels,
                    container_name=names.recovery,
                    extra_mounts=plan.mounts,
                    volume_name=recovery_volume,
                )
            )
            self._runtime.start(recovery.runtime_ref)
            self._wait_ready(recovery.runtime_ref)
            self._ensure_source_credential(
                environment, data_environment_id, identity, names, plan
            )
        finally:
            self._runtime.remove(names.recovery)
            self._runtime.remove_volume(recovery_volume)
        self.ensure_route(environment)

    def _ensure_source_credential(
        self,
        environment: MailEnvironment,
        data_environment_id: uuid.UUID,
        identity: StalwartIdentity,
        names: _Names,
        plan: StalwartPlan,
    ) -> None:
        if self._source_credentials is None:
            return
        self._source_credentials.ensure(
            SourceCredentialProvisionSpec(
                environment_id=data_environment_id,
                account_id=environment.account_id,
                network_name=names.network,
                endpoint=f"http://{names.recovery}:8080",
                admin_username="admin",
                admin_password=plan.recovery_environment["STALWART_ADMIN_PASSWORD"],
                account_name=identity.username,
                domain=identity.domain,
            )
        )

    def _mark_failed(self, environment: MailEnvironment, exc: Exception) -> None:
        self._registry.record_readiness(
            environment.environment_id, ok=False, at=datetime.now(UTC)
        )
        self._registry.update_status(
            environment.environment_id,
            MailEnvironmentStatus.FAILED,
            failure_code=type(exc).__name__,
            failure_message=str(exc)[:500],
        )

    def runtime_status(self, environment_id: uuid.UUID) -> RuntimeStatus:
        """Inspect the current runtime state without changing it."""
        environment = self._registry.get(environment_id)
        if environment.status is not MailEnvironmentStatus.READY:
            return RuntimeStatus(
                running=False,
                healthy=False,
                detail=environment.status.value,
            )
        names = _Names(self._prefix, environment.environment_id)
        return self._runtime.status(environment.runtime_ref or names.container)

    def restart(
        self,
        environment_id: uuid.UUID,
        identity: StalwartIdentity,
        *,
        operation_id: str | None = None,
    ) -> MailEnvironment:
        """Start, or recreate, an existing environment preserving its data."""
        environment = self._registry.get(environment_id)
        if environment.status not in (
            MailEnvironmentStatus.READY,
            MailEnvironmentStatus.FAILED,
        ):
            raise MailProvisioningError(
                f"mail environment {environment_id} is {environment.status.value} "
                "and cannot be restarted"
            )

        names = _Names(self._prefix, environment.environment_id)
        labels = self._labels(environment)
        current = self._runtime.status(environment.runtime_ref or names.container)
        if environment.status is MailEnvironmentStatus.READY and current.running:
            self.ensure_route(environment)
            self._registry.record_readiness(
                environment_id, ok=current.healthy, at=datetime.now(UTC)
            )
            return self._registry.get(environment_id)

        if environment.runtime_ref is not None and current.detail != "missing":
            # Make sure the per-user mail database, role, buckets and secrets
            # exist before starting the existing container.
            self._persistence.provision(environment_id=environment.environment_id)
            try:
                self._runtime.start(environment.runtime_ref)
                self._wait_ready(environment.runtime_ref)
                self.ensure_route(environment)
                self._registry.record_readiness(
                    environment_id, ok=True, at=datetime.now(UTC)
                )
                self._registry.update_status(
                    environment_id, MailEnvironmentStatus.READY
                )
                return self._registry.get(environment_id)
            except Exception:
                logger.warning(
                    "mail_runtime_start_failed_recreating",
                    extra={"environment_id": str(environment_id)},
                )

        # Missing/unrecoverable container: recreate it while keeping the same
        # persistent volume and database. Stale containers are removed first so
        # deterministic names can be reused.
        self._remove_containers(names)
        try:
            self._apply(environment, identity, names, labels)
        except Exception as exc:
            self._mark_failed(environment, exc)
            raise MailProvisioningError(
                f"mail environment {environment_id} restart failed"
            ) from exc
        return self._registry.get(environment_id)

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
        self._relay_credentials.revoke(environment_id=environment.environment_id)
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
        extra_mounts: Mapping[str, Mapping[str, str]] | None = None,
        volume_name: str | None = None,
    ) -> RuntimeSpec:
        container_env = dict(container_environment)
        mounts: dict[str, dict[str, str]] = {
            host: dict(config) for host, config in (extra_mounts or {}).items()
        }
        if self._ca_bundle_path:
            container_env["SSL_CERT_FILE"] = "/certs/rootCA.pem"
            mounts[self._ca_bundle_path] = {
                "bind": "/certs/rootCA.pem",
                "mode": "ro",
            }
        return RuntimeSpec(
            environment_id=environment.environment_id,
            container_name=container_name,
            volume_name=volume_name or names.volume,
            network_name=names.network,
            image=self._image,
            config_path=config_path,
            environment=container_env,
            labels=labels,
            mounts=mounts,
            memory_limit=self._memory_limit,
            nano_cpus=self._nano_cpus,
        )

    def _probe_lmtp(self, names: _Names, labels: dict[str, str]) -> None:
        """Verify the private LMTP listener accepts our ingress certificate.

        This is a real mutual-TLS handshake, not a TCP check: it fails if the
        server certificate is untrusted, the listener does not require/accept
        our client certificate, or the hostname does not match.
        """
        client = self._pki.ensure_client_certificate(
            common_name=self._ingress_certificate_name
        )
        ca_path = self._pki.ca_certificate_path()
        script = (
            "import socket,ssl;"
            "ctx=ssl.create_default_context(cafile='/certs/ca.pem');"
            "ctx.load_cert_chain('/certs/client.pem','/certs/client-key.pem');"
            f"s=socket.create_connection(('{names.container}',{self._lmtp_port}),"
            "timeout=10);"
            f"ss=ctx.wrap_socket(s,server_hostname='{names.container}');"
            "ss.close()"
        )
        exit_code = self._runtime.run_oneshot(
            OneShotSpec(
                image=self._probe_image,
                command=("python", "-c", script),
                environment={},
                network_name=self._edge_network,
                mounts={
                    ca_path: {"bind": "/certs/ca.pem", "mode": "ro"},
                    client.certificate_path: {
                        "bind": "/certs/client.pem",
                        "mode": "ro",
                    },
                    client.private_key_path: {
                        "bind": "/certs/client-key.pem",
                        "mode": "ro",
                    },
                },
                name=names.lmtp_probe,
                labels=labels,
                timeout_seconds=self._oneshot_timeout,
            )
        )
        if exit_code != 0:
            raise MailProvisioningError(
                f"LMTP mTLS probe for {names.container} exited with {exit_code}"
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
