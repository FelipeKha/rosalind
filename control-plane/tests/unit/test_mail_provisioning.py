from __future__ import annotations

import uuid
from dataclasses import asdict, replace
from datetime import datetime

import pytest

from rosalind_control_plane.application.ports.mail_environments import (
    ProvisioningDetails,
)
from rosalind_control_plane.application.ports.mail_persistence import (
    MailPersistence,
)
from rosalind_control_plane.application.ports.mail_pki import IssuedCertificate
from rosalind_control_plane.application.ports.mail_relay import RelayCredentials
from rosalind_control_plane.application.ports.mail_runtime import (
    OneShotSpec,
    RuntimeHandle,
    RuntimeSpec,
    RuntimeStatus,
)
from rosalind_control_plane.application.ports.source_credentials import (
    SourceCredentialProvisionSpec,
)
from rosalind_control_plane.application.ports.stalwart import (
    StalwartIdentity,
    StalwartPlan,
)
from rosalind_control_plane.application.services.mail_provisioning import (
    MailProvisioningError,
    MailProvisioningRequest,
    MailProvisioningService,
)
from rosalind_control_plane.domain.mail import (
    CURRENT_MAIL_CONFIG_VERSION,
    MailEnvironment,
    MailEnvironmentStatus,
    RuntimeType,
)


class FakeRegistry:
    def __init__(self) -> None:
        self.environments: dict[uuid.UUID, MailEnvironment] = {}
        self.by_operation: dict[str, MailEnvironment] = {}

    def create(
        self,
        *,
        account_id: uuid.UUID,
        provisioning_operation_id: str,
        runtime_type: RuntimeType = RuntimeType.DOCKER,
    ) -> MailEnvironment:
        existing = self.by_operation.get(provisioning_operation_id)
        if existing is not None:
            return self.environments[existing.environment_id]
        environment = MailEnvironment(
            environment_id=uuid.uuid4(),
            account_id=account_id,
            status=MailEnvironmentStatus.REQUESTED,
            runtime_type=runtime_type,
            provisioning_operation_id=provisioning_operation_id,
        )
        self.environments[environment.environment_id] = environment
        self.by_operation[provisioning_operation_id] = environment
        return environment

    def get(self, environment_id: uuid.UUID) -> MailEnvironment:
        return self.environments[environment_id]

    def find_live_for_account(self, account_id: uuid.UUID) -> MailEnvironment | None:
        return next(
            (
                environment
                for environment in self.environments.values()
                if environment.account_id == account_id
                and environment.status is not MailEnvironmentStatus.DELETED
            ),
            None,
        )

    def list_ready(self) -> tuple[MailEnvironment, ...]:
        return tuple(
            environment
            for environment in self.environments.values()
            if environment.status is MailEnvironmentStatus.READY
        )

    def get_by_operation_id(
        self, provisioning_operation_id: str
    ) -> MailEnvironment | None:
        return self.by_operation.get(provisioning_operation_id)

    def update_details(
        self, environment_id: uuid.UUID, details: ProvisioningDetails
    ) -> None:
        self.environments[environment_id] = replace(
            self.environments[environment_id], **asdict(details)
        )

    def update_status(
        self,
        environment_id: uuid.UUID,
        status: MailEnvironmentStatus,
        *,
        failure_code: str | None = None,
        failure_message: str | None = None,
    ) -> None:
        self.environments[environment_id] = replace(
            self.environments[environment_id],
            status=status,
            failure_code=failure_code,
            failure_message=failure_message,
        )

    def record_readiness(
        self, environment_id: uuid.UUID, *, ok: bool, at: datetime
    ) -> None:
        self.environments[environment_id] = replace(
            self.environments[environment_id],
            last_readiness_ok=ok,
            last_readiness_at=at,
        )


class FakePersistence:
    def __init__(self) -> None:
        self.provisioned: list[uuid.UUID] = []
        self.deprovisioned: list[uuid.UUID] = []

    def provision(self, *, environment_id: uuid.UUID) -> MailPersistence:
        self.provisioned.append(environment_id)
        return MailPersistence(
            postgres_cluster_id="mail-cluster",
            database_name=f"mail_env_{environment_id.hex}",
            database_secret_ref=f"mail/{environment_id}/db",
            s3_bucket=f"stalwart-{environment_id.hex}",
            s3_secret_ref=f"mail/{environment_id}/s3",
            object_prefix=f"mail/{environment_id}/",
        )

    def deprovision(
        self, *, environment_id: uuid.UUID, persistence: MailPersistence
    ) -> None:
        self.deprovisioned.append(environment_id)


class FakePki:
    def ca_certificate_path(self) -> str:
        return "/tmp/pki/ca.pem"

    def ensure_server_certificate(
        self, *, environment_id: uuid.UUID, common_name: str
    ) -> IssuedCertificate:
        return IssuedCertificate(
            certificate_path=f"/tmp/pki/{common_name}.pem",
            private_key_path=f"/tmp/pki/{common_name}-key.pem",
        )

    def ensure_client_certificate(self, *, common_name: str) -> IssuedCertificate:
        return IssuedCertificate(
            certificate_path=f"/tmp/pki/{common_name}.pem",
            private_key_path=f"/tmp/pki/{common_name}-key.pem",
        )


class FakeRelayCredentials:
    def __init__(self) -> None:
        self.revoked: list[uuid.UUID] = []

    def ensure(self, *, environment_id: uuid.UUID) -> RelayCredentials:
        return RelayCredentials(
            username=f"relay-{environment_id.hex}", password="relay-password"
        )

    def revoke(self, *, environment_id: uuid.UUID) -> None:
        self.revoked.append(environment_id)


class FakeRuntime:
    def __init__(self, *, oneshot_exit: int = 0, healthy: bool = True) -> None:
        self.calls: list[tuple[str, ...]] = []
        self.oneshot_exit = oneshot_exit
        self.healthy = healthy
        self.running = healthy
        self.status_detail: str | None = None

    def ensure_network(self, network_name: str) -> None:
        self.calls.append(("network", network_name))

    def connect_network(self, container_ref: str, network_name: str) -> None:
        self.calls.append(("connect-network", container_ref, network_name))

    def disconnect_network(self, container_ref: str, network_name: str) -> None:
        self.calls.append(("disconnect-network", container_ref, network_name))

    def ensure_volume(self, volume_name: str) -> None:
        self.calls.append(("volume", volume_name))

    def ensure_container(self, spec: RuntimeSpec) -> RuntimeHandle:
        self.calls.append(("container", spec.container_name))
        return RuntimeHandle(
            runtime_ref=f"ref-{spec.container_name}",
            private_endpoint=f"http://{spec.container_name}:8080",
        )

    def start(self, runtime_ref: str) -> None:
        self.calls.append(("start", runtime_ref))
        self.running = True
        self.status_detail = None

    def stop(self, runtime_ref: str) -> None:
        self.calls.append(("stop", runtime_ref))

    def remove(self, runtime_ref: str) -> None:
        self.calls.append(("remove", runtime_ref))

    def remove_network(self, network_name: str) -> None:
        self.calls.append(("remove-network", network_name))

    def remove_volume(self, volume_name: str) -> None:
        self.calls.append(("remove-volume", volume_name))

    def status(self, runtime_ref: str) -> RuntimeStatus:
        return RuntimeStatus(
            running=self.running,
            healthy=self.healthy if self.running else False,
            detail=self.status_detail,
        )

    def run_oneshot(self, spec: OneShotSpec) -> int:
        self.calls.append(("oneshot", spec.name))
        return self.oneshot_exit


class FakeConfigurator:
    def render(
        self,
        *,
        environment_id: uuid.UUID,
        persistence: MailPersistence,
        identity: StalwartIdentity,
        recovery_endpoint: str,
        tls: object,
        relay: object,
    ) -> StalwartPlan:
        return StalwartPlan(
            config_path="/tmp/config.json",
            plan_path="/tmp/plan.ndjson",
            config_ref=f"config/{environment_id.hex}",
            container_environment={
                "A": "1",
                "STALWART_ADMIN_PASSWORD": "admin-password",
            },
            recovery_environment={
                "B": "2",
                "STALWART_ADMIN_PASSWORD": "admin-password",
            },
            cli_environment={"C": "3"},
            mounts={},
        )


class FakeSourceCredentials:
    def __init__(self) -> None:
        self.specs: list[SourceCredentialProvisionSpec] = []
        self.revoked: list[tuple[uuid.UUID, uuid.UUID]] = []

    def ensure(self, spec: SourceCredentialProvisionSpec) -> str:
        self.specs.append(spec)
        return f"source/{spec.environment_id}/{spec.account_id}"

    def revoke(self, *, environment_id: uuid.UUID, account_id: uuid.UUID) -> None:
        self.revoked.append((environment_id, account_id))


class IncrementingClock:
    def __init__(self) -> None:
        self._now = 0.0

    def __call__(self) -> float:
        self._now += 1.0
        return self._now


def _request() -> MailProvisioningRequest:
    return MailProvisioningRequest(
        account_id=uuid.uuid4(),
        operation_id="provision:account",
        identity=StalwartIdentity(
            domain="rosalind.test",
            username="user-1",
            issuer_url="https://issuer.example",
            audience="stalwart-mail",
        ),
    )


def _service(
    *,
    registry: FakeRegistry | None = None,
    persistence: FakePersistence | None = None,
    runtime: FakeRuntime | None = None,
    source_credentials: FakeSourceCredentials | None = None,
    readiness_timeout: float = 5.0,
) -> tuple[MailProvisioningService, FakeRegistry, FakePersistence, FakeRuntime]:
    registry = registry or FakeRegistry()
    persistence = persistence or FakePersistence()
    runtime = runtime or FakeRuntime()
    service = MailProvisioningService(
        registry=registry,
        persistence=persistence,
        runtime=runtime,
        configurator=FakeConfigurator(),
        pki=FakePki(),
        relay_credentials=FakeRelayCredentials(),
        image="stalwart:test",
        cli_image="cli:test",
        gateway_container="rosalind-jmap-gateway",
        edge_network="rosalind-mail-edge",
        readiness_timeout_seconds=readiness_timeout,
        readiness_poll_seconds=0.1,
        clock=IncrementingClock(),
        sleep=lambda _: None,
        source_credentials=source_credentials,
    )
    return service, registry, persistence, runtime


def test_provision_happy_path_reaches_ready() -> None:
    service, registry, persistence, runtime = _service()
    request = _request()

    environment = service.provision(request)

    assert environment.status is MailEnvironmentStatus.READY
    assert environment.runtime_ref == "ref-rosalind-mail-" + (
        environment.environment_id.hex
    )
    assert environment.private_endpoint is not None
    assert environment.database_name == f"mail_env_{environment.environment_id.hex}"
    assert environment.s3_bucket == f"stalwart-{environment.environment_id.hex}"
    assert environment.last_readiness_ok is True
    assert persistence.provisioned == [environment.environment_id]
    assert (
        "connect-network",
        "rosalind-jmap-gateway",
        "rosalind-mail-" + environment.environment_id.hex + "-net",
    ) in runtime.calls
    assert (
        "oneshot",
        "rosalind-mail-" + environment.environment_id.hex + "-provision",
    ) in runtime.calls
    assert (
        "start",
        "ref-rosalind-mail-" + environment.environment_id.hex,
    ) in runtime.calls


def test_provision_retry_is_idempotent_once_ready() -> None:
    service, _, persistence, runtime = _service()
    request = _request()

    first = service.provision(request)
    calls_before = len(runtime.calls)
    second = service.provision(request)

    network = "rosalind-mail-" + first.environment_id.hex + "-net"
    runtime_ref = "ref-rosalind-mail-" + first.environment_id.hex
    assert first.environment_id == second.environment_id
    assert second.status is MailEnvironmentStatus.READY
    # A ready environment only re-asserts edge routing; it never re-provisions.
    assert runtime.calls[calls_before:] == [
        ("network", network),
        ("network", "rosalind-mail-edge"),
        ("connect-network", "rosalind-jmap-gateway", network),
        ("connect-network", runtime_ref, "rosalind-mail-edge"),
    ]
    assert persistence.provisioned == [first.environment_id]


def test_ensure_route_ignores_non_ready_environment() -> None:
    service, _, _, runtime = _service()
    environment = MailEnvironment(
        environment_id=uuid.uuid4(),
        account_id=uuid.uuid4(),
        status=MailEnvironmentStatus.REQUESTED,
    )

    service.ensure_route(environment)

    assert runtime.calls == []


def test_reconnect_ready_routes_reattaches_every_ready_environment() -> None:
    service, _, _, runtime = _service()
    first = service.provision(_request())
    second_request = MailProvisioningRequest(
        account_id=uuid.uuid4(),
        operation_id="provision:account-2",
        identity=StalwartIdentity(
            domain="rosalind.test",
            username="user-2",
            issuer_url="https://issuer.example",
            audience="stalwart-mail",
        ),
    )
    second = service.provision(second_request)
    runtime.calls.clear()

    count = service.reconnect_ready_routes()

    assert count == 2
    for environment in (first, second):
        network = "rosalind-mail-" + environment.environment_id.hex + "-net"
        assert ("network", network) in runtime.calls
        assert (
            "connect-network",
            "rosalind-jmap-gateway",
            network,
        ) in runtime.calls


def test_reconnect_ready_routes_continues_after_one_failure() -> None:
    class FlakyRuntime(FakeRuntime):
        def connect_network(self, container_ref: str, network_name: str) -> None:
            self.calls.append(("connect-network", container_ref, network_name))
            if network_name.endswith("0-net"):
                raise RuntimeError("network attach failed")

    registry = FakeRegistry()
    first = MailEnvironment(
        environment_id=uuid.UUID(int=0),
        account_id=uuid.uuid4(),
        status=MailEnvironmentStatus.READY,
    )
    second = MailEnvironment(
        environment_id=uuid.UUID(int=1),
        account_id=uuid.uuid4(),
        status=MailEnvironmentStatus.READY,
    )
    registry.environments[first.environment_id] = first
    registry.environments[second.environment_id] = second
    service, _, _, runtime = _service(registry=registry, runtime=FlakyRuntime())

    count = service.reconnect_ready_routes()

    assert count == 1
    assert (
        "connect-network",
        "rosalind-jmap-gateway",
        "rosalind-mail-" + first.environment_id.hex + "-net",
    ) in runtime.calls
    assert (
        "connect-network",
        "rosalind-jmap-gateway",
        "rosalind-mail-" + second.environment_id.hex + "-net",
    ) in runtime.calls


def test_provision_failure_marks_environment_failed() -> None:
    service, registry, _, _ = _service(runtime=FakeRuntime(oneshot_exit=1))

    with pytest.raises(MailProvisioningError):
        service.provision(_request())

    environment = next(iter(registry.environments.values()))
    assert environment.status is MailEnvironmentStatus.FAILED
    assert environment.failure_code == "MailProvisioningError"
    assert environment.last_readiness_ok is False


def test_provision_readiness_timeout_fails() -> None:
    service, registry, _, _ = _service(
        runtime=FakeRuntime(healthy=False), readiness_timeout=1.0
    )

    with pytest.raises(MailProvisioningError):
        service.provision(_request())

    environment = next(iter(registry.environments.values()))
    assert environment.status is MailEnvironmentStatus.FAILED


def test_two_accounts_get_distinct_environments() -> None:
    service, registry, persistence, runtime = _service()

    first = service.provision(
        MailProvisioningRequest(
            account_id=uuid.uuid4(),
            operation_id="provision:a",
            identity=StalwartIdentity(
                domain="rosalind.test",
                username="user-a",
                issuer_url="https://issuer.example",
                audience="stalwart-mail",
            ),
        )
    )
    second = service.provision(
        MailProvisioningRequest(
            account_id=uuid.uuid4(),
            operation_id="provision:b",
            identity=StalwartIdentity(
                domain="rosalind.test",
                username="user-b",
                issuer_url="https://issuer.example",
                audience="stalwart-mail",
            ),
        )
    )

    assert first.environment_id != second.environment_id
    assert first.database_name != second.database_name
    assert first.s3_bucket != second.s3_bucket
    assert first.runtime_ref != second.runtime_ref
    assert first.private_endpoint != second.private_endpoint
    assert persistence.provisioned == [first.environment_id, second.environment_id]
    isolated_networks = {
        call[2]
        for call in runtime.calls
        if call[0] == "connect-network" and call[2] != "rosalind-mail-edge"
    }
    assert len(isolated_networks) == 2
    assert len(registry.environments) == 2


def test_suspend_and_resume() -> None:
    service, _, _, runtime = _service()
    environment = service.provision(_request())

    suspended = service.suspend(environment.environment_id)
    assert suspended.status is MailEnvironmentStatus.SUSPENDED
    assert ("stop", environment.runtime_ref or "") in runtime.calls

    resumed = service.resume(environment.environment_id)
    assert resumed.status is MailEnvironmentStatus.READY


def test_delete_without_purge_keeps_data() -> None:
    service, _, persistence, runtime = _service()
    environment = service.provision(_request())

    deleted = service.delete(environment.environment_id)

    assert deleted.status is MailEnvironmentStatus.DELETED
    assert persistence.deprovisioned == []
    assert not any(call[0] == "remove-volume" for call in runtime.calls)


def test_delete_with_purge_removes_data() -> None:
    service, _, persistence, runtime = _service()
    environment = service.provision(_request())

    deleted = service.delete(environment.environment_id, purge_data=True)

    assert deleted.status is MailEnvironmentStatus.DELETED
    assert persistence.deprovisioned == [environment.environment_id]
    assert any(call[0] == "remove-volume" for call in runtime.calls)
    assert (
        "disconnect-network",
        "rosalind-jmap-gateway",
        "rosalind-mail-" + environment.environment_id.hex + "-net",
    ) in runtime.calls


def test_upgrade_recreates_container_and_sets_lmtp_route() -> None:
    service, registry, _, runtime = _service()
    environment = service.provision(_request())
    registry.environments[environment.environment_id] = replace(
        environment, lmtp_host=None, lmtp_port=None, config_version=0
    )
    runtime.calls.clear()

    upgraded = service.upgrade(environment.environment_id, _request().identity)

    name = "rosalind-mail-" + environment.environment_id.hex
    assert upgraded.status is MailEnvironmentStatus.READY
    assert upgraded.lmtp_host == name
    assert upgraded.lmtp_port == 24
    assert upgraded.config_version == CURRENT_MAIL_CONFIG_VERSION
    assert ("remove", name) in runtime.calls
    assert ("container", name) in runtime.calls


def test_upgrade_is_noop_once_config_is_current() -> None:
    service, _, _, runtime = _service()
    environment = service.provision(_request())
    runtime.calls.clear()

    result = service.upgrade(environment.environment_id, _request().identity)

    assert result.config_version == CURRENT_MAIL_CONFIG_VERSION
    assert runtime.calls == []


def test_runtime_status_reports_running_and_stopped() -> None:
    service, _, _, runtime = _service()
    environment = service.provision(_request())

    running = service.runtime_status(environment.environment_id)
    assert running.running is True
    assert running.healthy is True

    runtime.running = False
    runtime.status_detail = "exited"
    stopped = service.runtime_status(environment.environment_id)
    assert stopped.running is False
    assert stopped.detail == "exited"


def test_runtime_status_reports_missing_for_non_ready_environment() -> None:
    service, registry, _, _ = _service()
    environment = service.provision(_request())
    registry.environments[environment.environment_id] = replace(
        environment, status=MailEnvironmentStatus.SUSPENDED
    )

    status = service.runtime_status(environment.environment_id)

    assert status.running is False
    assert status.detail == "suspended"


def test_restart_starts_stopped_container_without_recreating() -> None:
    service, _, persistence, runtime = _service()
    environment = service.provision(_request())
    runtime.running = False
    runtime.status_detail = "exited"
    runtime.calls.clear()

    restarted = service.restart(environment.environment_id, _request().identity)

    assert restarted.status is MailEnvironmentStatus.READY
    assert ("start", environment.runtime_ref or "") in runtime.calls
    assert not any(call[0] == "container" for call in runtime.calls)
    assert not any(call[0] == "oneshot" for call in runtime.calls)
    assert persistence.provisioned.count(environment.environment_id) == 2


def test_restart_recreates_missing_container_preserving_persistence() -> None:
    service, _, persistence, runtime = _service()
    environment = service.provision(_request())
    runtime.running = False
    runtime.status_detail = "missing"
    runtime.calls.clear()

    restarted = service.restart(environment.environment_id, _request().identity)

    name = "rosalind-mail-" + environment.environment_id.hex
    assert restarted.status is MailEnvironmentStatus.READY
    assert ("remove", name) in runtime.calls
    assert ("container", name) in runtime.calls
    assert ("oneshot", name + "-provision") in runtime.calls
    assert persistence.provisioned.count(environment.environment_id) == 2
    assert not any(call[0] == "volume-remove" for call in runtime.calls)


def test_restart_recovers_failed_environment() -> None:
    service, registry, _, runtime = _service()
    environment = service.provision(_request())
    registry.environments[environment.environment_id] = replace(
        environment, status=MailEnvironmentStatus.FAILED
    )
    runtime.running = False
    runtime.status_detail = "missing"
    runtime.calls.clear()

    restarted = service.restart(environment.environment_id, _request().identity)

    assert restarted.status is MailEnvironmentStatus.READY


def test_restart_rejects_suspended_environment() -> None:
    service, _, _, _ = _service()
    environment = service.provision(_request())
    service.suspend(environment.environment_id)

    with pytest.raises(MailProvisioningError):
        service.restart(environment.environment_id, _request().identity)


def test_ensure_source_credentials_starts_temporary_recovery_container() -> None:
    credentials = FakeSourceCredentials()
    service, _, _, runtime = _service(source_credentials=credentials)
    environment = service.provision(_request())
    runtime.calls.clear()
    data_environment_id = uuid.uuid4()

    service.ensure_source_credentials(
        environment.environment_id,
        data_environment_id,
        _request().identity,
    )

    recovery_name = "rosalind-mail-" + environment.environment_id.hex + "-recovery"
    spec = credentials.specs[-1]
    assert spec.environment_id == data_environment_id
    assert spec.endpoint == f"http://{recovery_name}:8080"
    assert spec.admin_username == "admin"
    assert spec.admin_password == "admin-password"
    assert ("container", recovery_name) in runtime.calls
    assert ("remove", recovery_name) in runtime.calls
    assert ("remove-volume", f"{recovery_name}-data") in runtime.calls
    assert not any(
        call[0] == "start"
        and call[1] == f"ref-rosalind-mail-{environment.environment_id.hex}"
        for call in runtime.calls
    )
