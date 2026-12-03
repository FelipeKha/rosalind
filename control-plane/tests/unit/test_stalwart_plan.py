from __future__ import annotations

import json
import uuid
from pathlib import Path

from rosalind_control_plane.adapters.outbound.file_secrets import FileSecretStore
from rosalind_control_plane.adapters.outbound.stalwart_plan import (
    StalwartPlanRenderer,
)
from rosalind_control_plane.application.ports.mail_persistence import (
    MailPersistence,
)
from rosalind_control_plane.application.ports.stalwart import StalwartIdentity


def _persistence(
    environment_id: uuid.UUID, secrets: FileSecretStore
) -> MailPersistence:
    database_ref = f"mail/{environment_id}/db"
    s3_ref = f"mail/{environment_id}/s3"
    secrets.put(database_ref, "db-password")
    secrets.put(
        s3_ref,
        json.dumps({"access_key_id": "access", "secret_access_key": "secret"}),
    )
    return MailPersistence(
        postgres_cluster_id="mail-cluster",
        database_name=f"mail_env_{environment_id.hex}",
        database_secret_ref=database_ref,
        s3_bucket=f"stalwart-{environment_id.hex}",
        s3_secret_ref=s3_ref,
        object_prefix=f"mail/{environment_id}/",
    )


def _identity() -> StalwartIdentity:
    return StalwartIdentity(
        domain="rosalind.test",
        username="user-1",
        issuer_url="https://issuer.example/realms/rosalind",
        audience="stalwart-mail",
    )


def test_render_writes_config_and_plan(tmp_path: Path) -> None:
    secrets = FileSecretStore(tmp_path / "secrets")
    renderer = StalwartPlanRenderer(
        config_root=tmp_path / "config",
        secrets=secrets,
        postgres_host="mail-db",
        postgres_port=5432,
        s3_endpoint_url="http://mail-s3:8333",
    )
    environment_id = uuid.uuid4()
    persistence = _persistence(environment_id, secrets)

    plan = renderer.render(
        environment_id=environment_id,
        persistence=persistence,
        identity=_identity(),
        recovery_endpoint="http://recovery:8080",
    )

    config = json.loads(Path(plan.config_path).read_text())
    assert config["@type"] == "PostgreSql"
    assert config["database"] == persistence.database_name
    assert config["authSecret"]["variableName"] == "STALWART_PG_PASSWORD"

    lines = [
        json.loads(line)
        for line in Path(plan.plan_path).read_text().splitlines()
        if line
    ]
    domain = next(line for line in lines if line.get("object") == "Domain")
    assert domain["value"]["domain"]["name"] == "rosalind.test"

    blob = next(line for line in lines if line.get("object") == "BlobStore")
    assert blob["value"]["bucket"] == persistence.s3_bucket

    directory = next(line for line in lines if line.get("object") == "Directory")
    assert directory["value"]["directory"]["issuerUrl"] == _identity().issuer_url

    authentication = next(
        line for line in lines if line.get("object") == "Authentication"
    )
    assert authentication["value"]["directoryId"] == "#directory"

    assert Path(plan.plan_path).stat().st_mode & 0o777 == 0o600
    assert Path(plan.config_path).stat().st_mode & 0o777 == 0o644


def test_render_environment_and_secret_handling(tmp_path: Path) -> None:
    secrets = FileSecretStore(tmp_path / "secrets")
    renderer = StalwartPlanRenderer(
        config_root=tmp_path / "config",
        secrets=secrets,
        postgres_host="mail-db",
        postgres_port=5432,
        s3_endpoint_url="http://mail-s3:8333",
    )
    environment_id = uuid.uuid4()
    persistence = _persistence(environment_id, secrets)

    first = renderer.render(
        environment_id=environment_id,
        persistence=persistence,
        identity=_identity(),
        recovery_endpoint="http://recovery:8080",
    )
    second = renderer.render(
        environment_id=environment_id,
        persistence=persistence,
        identity=_identity(),
        recovery_endpoint="http://recovery:8080",
    )

    assert first == second
    assert first.container_environment["STALWART_PG_PASSWORD"] == "db-password"
    assert first.container_environment["STALWART_S3_ACCESS_KEY_ID"] == "access"
    assert first.recovery_environment["STALWART_RECOVERY_MODE"] == "1"
    assert (
        first.recovery_environment["STALWART_ADMIN_PASSWORD"]
        == (first.container_environment["STALWART_ADMIN_PASSWORD"])
    )
    assert first.cli_environment == {
        "STALWART_URL": "http://recovery:8080",
        "STALWART_USER": "admin",
        "STALWART_PASSWORD": first.container_environment["STALWART_ADMIN_PASSWORD"],
    }
