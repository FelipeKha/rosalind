"""Provision a read-only Stalwart app password for source integration.

v1.2.2 refuses secondary credentials in the Account object and the CLI does not
expose the JMAP method ``accountId``, so this adapter runs a short admin JMAP
call from a one-shot container on the environment network. The server returns
the app-password secret only at creation time; it is written to a mounted
output file, stored in the secret store, and never logged.
"""

from __future__ import annotations

import json
import tempfile
import uuid
from collections.abc import Mapping
from pathlib import Path

from rosalind_control_plane.adapters.outbound.stalwart_plan import (
    SOURCE_CREDENTIAL_DESCRIPTION,
    SOURCE_CREDENTIAL_PERMISSIONS,
)
from rosalind_control_plane.application.ports.mail_runtime import (
    OneShotSpec,
    RuntimeProvisioner,
)
from rosalind_control_plane.application.ports.provisioning import (
    SourceCredentialRegistry,
)
from rosalind_control_plane.application.ports.secrets import SecretStore
from rosalind_control_plane.application.ports.source_credentials import (
    SourceCredentialError,
    SourceCredentialProvisionSpec,
)

__all__ = ["StalwartSourceCredentialProvisioner"]

_SCRIPT = r"""
import base64
import json
import os
import urllib.request

BASE = os.environ["STALWART_URL"].rstrip("/")
USER = os.environ["STALWART_USER"]
PASSWORD = os.environ["STALWART_PASSWORD"]
with open("/work/request.json", encoding="utf-8") as fh:
    REQUEST = json.load(fh)


def _token():
    return base64.b64encode(f"{USER}:{PASSWORD}".encode()).decode()


def _get(path):
    request = urllib.request.Request(
        BASE + path, headers={"Authorization": "Basic " + _token()}
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def _call(method, args):
    payload = {
        "using": ["urn:ietf:params:jmap:core", "urn:stalwart:jmap"],
        "methodCalls": [[method, args, "c1"]],
    }
    request = urllib.request.Request(
        BASE + "/jmap/",
        data=json.dumps(payload).encode(),
        headers={
            "Authorization": "Basic " + _token(),
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        body = json.load(response)
    name, result, _ = body["methodResponses"][0]
    if name == "error":
        raise RuntimeError("jmap error: " + json.dumps(result))
    return result


def _write(result):
    path = "/out/result.json"
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(result, fh)
    os.chmod(path, 0o600)


def main():
    session = _get("/.well-known/jmap")
    admin_account = (session.get("primaryAccounts") or {}).get("urn:stalwart:jmap")
    if not admin_account:
        raise RuntimeError("no admin JMAP account")
    accounts = _call("x:Account/query", {"accountId": admin_account}).get("ids", [])
    target_email = REQUEST["account_name"] + "@" + REQUEST["domain"]
    target_id = None
    if accounts:
        fetched = _call(
            "x:Account/get", {"accountId": admin_account, "ids": accounts}
        )
        for account in fetched.get("list", []):
            if account.get("emailAddress") == target_email:
                target_id = account["id"]
                break
    if target_id is None:
        raise RuntimeError("source account not found")
    existing = _call(
        "x:AppPassword/get", {"accountId": target_id, "ids": None}
    ).get("list", [])
    matches = [c for c in existing if c.get("description") == REQUEST["description"]]
    if REQUEST.get("mode") == "destroy":
        ids = [c["id"] for c in matches]
        if ids:
            _call("x:AppPassword/set", {"accountId": target_id, "destroy": ids})
        _write({"status": "revoked"})
        return
    if matches and not REQUEST.get("rotate"):
        _write({"status": "exists", "id": matches[0]["id"]})
        return
    if matches:
        _call(
            "x:AppPassword/set",
            {"accountId": target_id, "destroy": [c["id"] for c in matches]},
        )
    created = _call(
        "x:AppPassword/set",
        {
            "accountId": target_id,
            "create": {
                "0": {
                    "description": REQUEST["description"],
                    "permissions": REQUEST["permissions"],
                    "allowedIps": REQUEST["allowedIps"],
                }
            },
        },
    ).get("created", {}).get("0")
    if not created or "secret" not in created:
        raise RuntimeError("app password creation returned no secret")
    _write({"status": "created", "id": created.get("id"), "secret": created["secret"]})


try:
    main()
except Exception as exc:  # noqa: BLE001 - report a safe category, never a secret
    _write({"status": "error", "error": type(exc).__name__})
    raise
"""


class StalwartSourceCredentialProvisioner:
    def __init__(
        self,
        *,
        runtime: RuntimeProvisioner,
        registry: SourceCredentialRegistry,
        secrets: SecretStore,
        image: str = "python:3.14-slim",
        work_root: Path | None = None,
        allowed_ips: tuple[str, ...] = (),
        timeout_seconds: float = 60.0,
    ) -> None:
        self._runtime = runtime
        self._registry = registry
        self._secrets = secrets
        self._image = image
        self._work_root = work_root
        self._allowed_ips = allowed_ips
        self._timeout = timeout_seconds

    def ensure(self, spec: SourceCredentialProvisionSpec) -> str:
        secret_ref = _secret_ref(spec.environment_id, spec.account_id)
        rotate = not self._has_secret(secret_ref)
        result = self._run(spec, mode="ensure", rotate=rotate)
        status = result.get("status")
        if status == "created":
            secret = result.get("secret")
            if not isinstance(secret, str) or not secret:
                raise SourceCredentialError("source credential returned no secret")
            self._secrets.put(secret_ref, secret)
            self._register(spec, secret_ref, result.get("id"))
        elif status == "exists":
            self._register(spec, secret_ref, result.get("id"))
        else:
            detail = result.get("error")
            suffix = f": {detail}" if isinstance(detail, str) and detail else ""
            raise SourceCredentialError(
                f"source credential provisioning failed ({status}{suffix})"
            )
        return secret_ref

    def revoke(self, *, environment_id: uuid.UUID, account_id: uuid.UUID) -> None:
        registered = self._registry.get_source_credential(environment_id, account_id)
        if registered is None:
            return
        secret_ref = registered.secret_ref
        # The account/domain/network are not stored here; revoke is best-effort
        # at the registry level when the environment is being torn down.
        self._secrets.delete(secret_ref)

    def _run(
        self, spec: SourceCredentialProvisionSpec, *, mode: str, rotate: bool
    ) -> Mapping[str, object]:
        if self._work_root is not None:
            self._work_root.mkdir(parents=True, exist_ok=True)
        work = Path(
            tempfile.mkdtemp(prefix="rosalind-source-cred-", dir=self._work_root)
        )
        try:
            script = work / "run.py"
            request = work / "request.json"
            output = work / "out"
            script.write_text(_SCRIPT, encoding="utf-8")
            output.mkdir()
            request.write_text(
                json.dumps(
                    {
                        "mode": mode,
                        "rotate": rotate,
                        "account_name": spec.account_name,
                        "domain": spec.domain,
                        "description": SOURCE_CREDENTIAL_DESCRIPTION,
                        "permissions": {
                            "@type": "Replace",
                            "permissions": {
                                name: True for name in SOURCE_CREDENTIAL_PERMISSIONS
                            },
                        },
                        "allowedIps": {ip: True for ip in self._allowed_ips},
                    }
                ),
                encoding="utf-8",
            )
            exit_code = self._runtime.run_oneshot(
                OneShotSpec(
                    image=self._image,
                    command=("python", "/work/run.py"),
                    environment={
                        "STALWART_URL": spec.endpoint,
                        "STALWART_USER": spec.admin_username,
                        "STALWART_PASSWORD": spec.admin_password,
                    },
                    network_name=spec.network_name,
                    mounts={
                        str(script): {"bind": "/work/run.py", "mode": "ro"},
                        str(request): {
                            "bind": "/work/request.json",
                            "mode": "ro",
                        },
                        str(output): {"bind": "/out", "mode": "rw"},
                    },
                    timeout_seconds=self._timeout,
                )
            )
            result_path = output / "result.json"
            if not result_path.exists():
                raise SourceCredentialError(
                    f"source credential one-shot failed ({exit_code})"
                )
            return json.loads(result_path.read_text(encoding="utf-8"))
        finally:
            _remove_tree(work)

    def _has_secret(self, secret_ref: str) -> bool:
        try:
            self._secrets.get(secret_ref)
        except KeyError:
            return False
        return True

    def _register(
        self,
        spec: SourceCredentialProvisionSpec,
        secret_ref: str,
        app_password_id: object,
    ) -> None:
        self._registry.register_source_credential(
            environment_id=spec.environment_id,
            account_id=spec.account_id,
            mailbox_address=f"{spec.account_name}@{spec.domain}",
            stalwart_app_password_id=(
                str(app_password_id) if app_password_id is not None else None
            ),
            secret_ref=secret_ref,
        )


def _secret_ref(environment_id: uuid.UUID, account_id: uuid.UUID) -> str:
    return f"source/{environment_id}/{account_id}"


def _remove_tree(path: Path) -> None:
    import shutil

    shutil.rmtree(path, ignore_errors=True)
