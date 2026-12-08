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
from rosalind_control_plane.application.ports.stalwart import (
    StalwartIdentity,
    StalwartRelay,
    StalwartTlsMaterial,
)


def _tls(tmp_path: Path) -> StalwartTlsMaterial:
    return StalwartTlsMaterial(
        certificate_path=str(tmp_path / "pki" / "lmtp.pem"),
        private_key_path=str(tmp_path / "pki" / "lmtp-key.pem"),
        client_ca_path=str(tmp_path / "pki" / "ca.pem"),
    )


def _relay() -> StalwartRelay:
    return StalwartRelay(
        host="postfix-egress",
        port=587,
        username="relay-abc",
        password="secret",
    )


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
        tls=_tls(tmp_path),
        relay=_relay(),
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
    certificate = next(line for line in lines if line.get("object") == "Certificate")
    assert certificate["matchOn"] == ["certificate"]
    assert certificate["value"]["lmtp"]["certificate"]["@type"] == "File"

    domain = next(line for line in lines if line.get("object") == "Domain")
    assert domain["value"]["domain"]["name"] == "rosalind.test"
    assert domain["value"]["domain"]["allowRelaying"] is True

    blob = next(line for line in lines if line.get("object") == "BlobStore")
    assert blob["value"]["bucket"] == persistence.s3_bucket

    directory = next(line for line in lines if line.get("object") == "Directory")
    assert directory["value"]["directory"]["issuerUrl"] == _identity().issuer_url

    authentication = next(
        line for line in lines if line.get("object") == "Authentication"
    )
    assert authentication["value"]["directoryId"] == "#directory"

    listener = next(
        line
        for line in lines
        if line.get("object") == "NetworkListener" and line["value"].get("lmtp")
    )
    lmtp = listener["value"]["lmtp"]
    assert lmtp["protocol"] == "lmtp"
    assert lmtp["implicitTls"] is True
    assert lmtp["tlsClientAuth"]["@type"] == "Required"

    route = next(
        line
        for line in lines
        if line.get("object") == "MtaRoute" and line["value"].get("smarthost")
    )
    relay_route = route["value"]["smarthost"]
    assert relay_route["host"] == "postfix-egress"
    assert relay_route["port"] == 587
    assert relay_route["auth"]["username"] == "relay-abc"

    strategy = next(
        line for line in lines if line.get("object") == "MtaOutboundStrategy"
    )
    route = strategy["value"]["route"]
    assert (
        route["match"]["0"]["if"]
        == "source == 'authenticated' && is_local_domain(rcpt_domain)"
    )
    assert route["match"]["0"]["then"] == "'smarthost'"
    assert route["match"]["1"]["then"] == "'local'"
    assert route["else"] == "'smarthost'"
    schedule = strategy["value"]["schedule"]
    assert schedule["match"]["0"]["then"] == "'dsn'"
    assert schedule["match"]["1"]["then"] == "'report'"
    assert schedule["else"] == "'remote'"
    auth = next(line for line in lines if line.get("object") == "MtaStageAuth")
    assert auth["value"]["require"] == {
        "else": "local_port != 25 && protocol != 'lmtp'"
    }

    assert plan.container_environment["STALWART_RELAY_USERNAME"] == "relay-abc"
    assert plan.container_environment["STALWART_RELAY_PASSWORD"] == "secret"
    tls = _tls(tmp_path)
    assert set(plan.mounts) == {
        tls.certificate_path,
        tls.private_key_path,
        tls.client_ca_path,
    }

    assert Path(plan.plan_path).stat().st_mode & 0o777 == 0o644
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
        tls=_tls(tmp_path),
        relay=_relay(),
    )
    second = renderer.render(
        environment_id=environment_id,
        persistence=persistence,
        identity=_identity(),
        recovery_endpoint="http://recovery:8080",
        tls=_tls(tmp_path),
        relay=_relay(),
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
