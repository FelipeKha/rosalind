from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

import pytest

from rosalind_control_plane.adapters.outbound.file_secrets import FileSecretStore
from rosalind_control_plane.adapters.outbound.stalwart_source_credentials import (
    StalwartSourceCredentialProvisioner,
)
from rosalind_control_plane.application.ports.provisioning import (
    RegisteredSourceCredential,
)
from rosalind_control_plane.application.ports.source_credentials import (
    SourceCredentialProvisionSpec,
)


class FakeRuntime:
    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []

    def run_oneshot(self, spec: Any) -> int:
        mounts = spec.mounts
        request_host = next(
            host for host, cfg in mounts.items() if cfg["bind"] == "/work/request.json"
        )
        out_host = next(host for host, cfg in mounts.items() if cfg["bind"] == "/out")
        request = json.loads(Path(request_host).read_text())
        self.requests.append(request)
        if request["mode"] == "destroy":
            result = {"status": "revoked"}
        elif request.get("rotate"):
            result = {"status": "created", "id": "ap-1", "secret": "app_secret"}
        else:
            result = {"status": "exists", "id": "ap-1"}
        (Path(out_host) / "result.json").write_text(json.dumps(result))
        return 0


class FakeRegistry:
    def __init__(self) -> None:
        self.rows: dict[tuple[uuid.UUID, uuid.UUID], RegisteredSourceCredential] = {}

    def register_source_credential(
        self,
        *,
        environment_id: uuid.UUID,
        account_id: uuid.UUID,
        mailbox_address: str,
        stalwart_app_password_id: str | None,
        secret_ref: str,
    ) -> None:
        self.rows[(environment_id, account_id)] = RegisteredSourceCredential(
            mailbox_address=mailbox_address,
            stalwart_app_password_id=stalwart_app_password_id,
            secret_ref=secret_ref,
        )

    def get_source_credential(
        self, environment_id: uuid.UUID, account_id: uuid.UUID
    ) -> RegisteredSourceCredential | None:
        return self.rows.get((environment_id, account_id))


def _spec(
    environment_id: uuid.UUID, account_id: uuid.UUID
) -> SourceCredentialProvisionSpec:
    return SourceCredentialProvisionSpec(
        environment_id=environment_id,
        account_id=account_id,
        network_name="net",
        endpoint="http://stalwart:8080",
        admin_username="admin",
        admin_password="admin-secret",
        account_name="user-1",
        domain="rosalind.test",
    )


def test_ensure_creates_and_stores_read_only_secret(tmp_path: Path) -> None:
    runtime = FakeRuntime()
    registry = FakeRegistry()
    secrets = FileSecretStore(tmp_path / "secrets")
    provisioner = StalwartSourceCredentialProvisioner(
        runtime=runtime,  # type: ignore[arg-type]
        registry=registry,  # type: ignore[arg-type]
        secrets=secrets,
        work_root=tmp_path / "work",
        allowed_ips=("172.30.0.0/16",),
    )
    environment_id = uuid.uuid4()
    account_id = uuid.uuid4()

    secret_ref = provisioner.ensure(_spec(environment_id, account_id))

    assert secret_ref == f"source/{environment_id}/{account_id}"
    assert secrets.get(secret_ref) == "app_secret"
    row = registry.get_source_credential(environment_id, account_id)
    assert row is not None
    assert row.mailbox_address == "user-1@rosalind.test"
    assert row.stalwart_app_password_id == "ap-1"
    request = runtime.requests[0]
    assert request["permissions"]["@type"] == "Replace"
    assert request["permissions"]["permissions"]["jmapEmailGet"] is True
    assert "jmapEmailCreate" not in request["permissions"]["permissions"]
    assert request["allowedIps"] == {"172.30.0.0/16": True}


def test_ensure_is_idempotent_when_secret_exists(tmp_path: Path) -> None:
    runtime = FakeRuntime()
    registry = FakeRegistry()
    secrets = FileSecretStore(tmp_path / "secrets")
    provisioner = StalwartSourceCredentialProvisioner(
        runtime=runtime,  # type: ignore[arg-type]
        registry=registry,  # type: ignore[arg-type]
        secrets=secrets,
        work_root=tmp_path / "work",
    )
    environment_id = uuid.uuid4()
    account_id = uuid.uuid4()
    provisioner.ensure(_spec(environment_id, account_id))

    provisioner.ensure(_spec(environment_id, account_id))

    assert runtime.requests[1]["rotate"] is False
    assert secrets.get(f"source/{environment_id}/{account_id}") == "app_secret"


def test_revoke_deletes_secret(tmp_path: Path) -> None:
    runtime = FakeRuntime()
    registry = FakeRegistry()
    secrets = FileSecretStore(tmp_path / "secrets")
    provisioner = StalwartSourceCredentialProvisioner(
        runtime=runtime,  # type: ignore[arg-type]
        registry=registry,  # type: ignore[arg-type]
        secrets=secrets,
        work_root=tmp_path / "work",
    )
    environment_id = uuid.uuid4()
    account_id = uuid.uuid4()
    ref = provisioner.ensure(_spec(environment_id, account_id))

    provisioner.revoke(environment_id=environment_id, account_id=account_id)

    with pytest.raises(KeyError):
        secrets.get(ref)
