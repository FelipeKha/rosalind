from __future__ import annotations

import json
import shutil
import subprocess
import time
import uuid
from pathlib import Path

import pytest

from rosalind_control_plane.adapters.outbound.file_mail_pki import (
    FileMailCertificateAuthority,
)
from rosalind_control_plane.adapters.outbound.file_secrets import FileSecretStore
from rosalind_control_plane.adapters.outbound.stalwart_plan import (
    StalwartPlanRenderer,
)
from rosalind_control_plane.application.ports.mail_persistence import MailPersistence
from rosalind_control_plane.application.ports.stalwart import (
    StalwartIdentity,
    StalwartRelay,
    StalwartTlsMaterial,
)

STALWART_IMAGE = "stalwartlabs/stalwart:v1.2.2"
CLI_IMAGE = "stalwartlabs/cli:2.0.1"


def _docker_available() -> bool:
    if shutil.which("docker") is None:
        return False
    try:
        result = subprocess.run(
            ["docker", "info"], capture_output=True, timeout=10, check=False
        )
    except OSError, subprocess.SubprocessError:
        return False
    return result.returncode == 0


pytestmark = pytest.mark.skipif(
    not _docker_available(), reason="Docker daemon is not available"
)


def _render(tmp_path: Path, postgres_host: str) -> tuple[Path, Path, Path, str]:
    secrets = FileSecretStore(tmp_path / "secrets")
    environment_id = uuid.uuid4()
    database = f"mail_env_{environment_id.hex}"
    db_ref = f"mail/{environment_id}/db"
    s3_ref = f"mail/{environment_id}/s3"
    secrets.put(db_ref, "db-password")
    secrets.put(
        s3_ref,
        json.dumps({"access_key_id": "access", "secret_access_key": "secret"}),
    )
    persistence = MailPersistence(
        postgres_cluster_id="mail-local",
        database_name=database,
        database_secret_ref=db_ref,
        s3_bucket=f"stalwart-{environment_id.hex}",
        s3_secret_ref=s3_ref,
        object_prefix=f"mail/{environment_id}/",
    )
    ca = FileMailCertificateAuthority(root=tmp_path / "pki")
    server = ca.ensure_server_certificate(
        environment_id=environment_id, common_name="rosalind-mail-test"
    )
    renderer = StalwartPlanRenderer(
        config_root=tmp_path / "config",
        secrets=secrets,
        postgres_host=postgres_host,
        postgres_port=5432,
        s3_endpoint_url="http://s3:8333",
        lmtp_port=24,
    )
    plan = renderer.render(
        environment_id=environment_id,
        persistence=persistence,
        identity=StalwartIdentity(
            domain="rosalind.test",
            username="user-1",
            issuer_url="https://auth.rosalind.test/realms/rosalind",
            audience="stalwart-mail",
        ),
        recovery_endpoint="http://stalwart:8080",
        tls=StalwartTlsMaterial(
            certificate_path=server.certificate_path,
            private_key_path=server.private_key_path,
            client_ca_path=ca.ca_certificate_path(),
        ),
        relay=StalwartRelay(
            host="postfix-egress", port=587, username="relay-abc", password="secret"
        ),
    )
    mount = tmp_path / "tlsmount"
    mount.mkdir()
    (mount / "lmtp.pem").write_bytes(Path(server.certificate_path).read_bytes())
    (mount / "lmtp-key.pem").write_bytes(Path(server.private_key_path).read_bytes())
    (mount / "client-ca.pem").write_bytes(Path(ca.ca_certificate_path()).read_bytes())
    return Path(plan.plan_path), Path(plan.config_path), mount, database


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(args, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        print("COMMAND:", " ".join(args))
        print("STDOUT:", result.stdout)
        print("STDERR:", result.stderr)
        raise subprocess.CalledProcessError(
            result.returncode, args, result.stdout, result.stderr
        )
    return result


def test_local_domain_route_resolves_to_smarthost(tmp_path: Path) -> None:
    suffix = uuid.uuid4().hex[:8]
    network = f"rosalind-test-{suffix}"
    postgres = f"rosalind-test-pg-{suffix}"
    stalwart = f"rosalind-test-sw-{suffix}"
    plan_path, config_path, tls_mount, database = _render(tmp_path, postgres)

    _run("docker", "network", "create", network)
    try:
        _run(
            "docker",
            "run",
            "-d",
            "--name",
            postgres,
            "--network",
            network,
            "-e",
            f"POSTGRES_USER={database}",
            "-e",
            "POSTGRES_PASSWORD=db-password",
            "-e",
            f"POSTGRES_DB={database}",
            "postgres:16",
        )
        for _ in range(30):
            ready = subprocess.run(
                [
                    "docker",
                    "exec",
                    postgres,
                    "pg_isready",
                    "-U",
                    database,
                    "-d",
                    database,
                ],
                capture_output=True,
                check=False,
            )
            if ready.returncode == 0:
                break
            time.sleep(1)
        else:
            pytest.fail("PostgreSQL test container did not become ready")

        _run(
            "docker",
            "run",
            "-d",
            "--name",
            stalwart,
            "--network",
            network,
            "-e",
            "STALWART_PG_PASSWORD=db-password",
            "-e",
            "STALWART_RECOVERY_MODE=1",
            "-e",
            "STALWART_RECOVERY_ADMIN=admin:testpass",
            "-e",
            "STALWART_RECOVERY_MODE_BIND=0.0.0.0",
            "-e",
            "STALWART_RECOVERY_MODE_PORT=8080",
            "-v",
            f"{config_path}:/etc/stalwart/config.json:ro",
            "-v",
            f"{tls_mount}:/etc/stalwart/tls:ro",
            STALWART_IMAGE,
        )
        is_ready = False
        for _ in range(90):
            running = subprocess.run(
                ["docker", "inspect", "-f", "{{.State.Running}}", stalwart],
                capture_output=True,
                text=True,
                check=False,
            )
            if running.stdout.strip() != "true":
                break
            probe = subprocess.run(
                [
                    "docker",
                    "exec",
                    stalwart,
                    "curl",
                    "-s",
                    "-o",
                    "/dev/null",
                    "-w",
                    "%{http_code}",
                    "http://127.0.0.1:8080/api/schema",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            if probe.returncode == 0 and probe.stdout.strip() in {"200", "401", "307"}:
                is_ready = True
                break
            time.sleep(1)
        if not is_ready:
            logs = subprocess.run(
                ["docker", "logs", stalwart],
                capture_output=True,
                text=True,
                check=False,
            )
            pytest.fail(
                "Stalwart did not become ready:\n" + logs.stdout + "\n" + logs.stderr
            )

        ip = subprocess.run(
            [
                "docker",
                "inspect",
                "-f",
                f'{{{{(index .NetworkSettings.Networks "{network}").IPAddress}}}}',
                stalwart,
            ],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        url = f"http://{ip}:8080"

        _run(
            "docker",
            "run",
            "--rm",
            "--network",
            network,
            "-v",
            f"{plan_path.parent}:/plan:ro",
            CLI_IMAGE,
            "apply",
            "--file",
            "/plan/plan.ndjson",
            "--url",
            url,
            "--user",
            "admin",
            "--password",
            "testpass",
        )

        output = _run(
            "docker",
            "run",
            "--rm",
            "--network",
            network,
            CLI_IMAGE,
            "get",
            "MtaOutboundStrategy",
            "--url",
            url,
            "--user",
            "admin",
            "--password",
            "testpass",
            "--json",
        ).stdout
        payload = next(
            json.loads(line)
            for line in reversed(output.splitlines())
            if line.strip().startswith("{")
        )
        route = payload["route"]
        assert (
            route["match"]["0"]["if"]
            == "source == 'authenticated' && is_local_domain(rcpt_domain)"
        )
        assert route["match"]["0"]["then"] == "'smarthost'"
        assert route["match"]["1"]["then"] == "'local'"
        assert route["else"] == "'smarthost'"
        schedule = payload["schedule"]
        assert schedule["match"]["0"]["then"] == "'dsn'"
        assert schedule["match"]["1"]["then"] == "'report'"
        assert schedule["else"] == "'remote'"

        domains_output = _run(
            "docker",
            "run",
            "--rm",
            "--network",
            network,
            CLI_IMAGE,
            "query",
            "Domain",
            "--fields",
            "name,allowRelaying",
            "--url",
            url,
            "--user",
            "admin",
            "--password",
            "testpass",
            "--json",
        ).stdout.strip()
        if domains_output.startswith("["):
            domains = json.loads(domains_output)
        else:
            domains = [
                json.loads(line)
                for line in domains_output.splitlines()
                if line.strip().startswith("{")
            ]
        rosalind = next(
            domain for domain in domains if domain.get("name") == "rosalind.test"
        )
        assert rosalind.get("allowRelaying") is True
    finally:
        subprocess.run(
            ["docker", "rm", "-f", stalwart, postgres],
            capture_output=True,
            check=False,
        )
        subprocess.run(
            ["docker", "network", "rm", network],
            capture_output=True,
            check=False,
        )
