"""Render Stalwart data-store config and provisioning plans.

This adapter writes two files per environment under the configured root:

* ``config.json`` — the PostgreSQL data-store configuration.
* ``plan.ndjson`` — the idempotent provisioning plan (domain, account, stores,
  listeners, OIDC directory).

Secrets are passed to the containers as environment variables; the plan
contains no secrets (only environment-variable references), so it is written
``0644``. That lets the unprivileged Stalwart CLI container read the
bind-mounted file.
"""

from __future__ import annotations

import json
import os
import uuid
from pathlib import Path
from secrets import token_urlsafe

from rosalind_control_plane.application.ports.mail_persistence import (
    MailPersistence,
)
from rosalind_control_plane.application.ports.secrets import SecretStore
from rosalind_control_plane.application.ports.stalwart import (
    StalwartIdentity,
    StalwartPlan,
    StalwartRelay,
    StalwartTlsMaterial,
)

__all__ = ["StalwartPlanRenderer"]

_LMTP_LISTENER_NAME = "lmtp"
_SMARTHOST_ROUTE_NAME = "smarthost"
_TLS_MOUNT_DIR = "/etc/stalwart/tls"

#: Read-only app password the source-integration worker uses to sync a mailbox.
SOURCE_CREDENTIAL_DESCRIPTION = "rosalind-source-integration"
SOURCE_CREDENTIAL_PERMISSIONS: tuple[str, ...] = (
    "authenticate",
    "jmapEmailGet",
    "jmapEmailChanges",
    "jmapEmailQuery",
    "jmapEmailQueryChanges",
    "jmapMailboxGet",
    "jmapMailboxChanges",
    "jmapMailboxQuery",
    "jmapBlobGet",
)


class StalwartPlanRenderer:
    def __init__(
        self,
        *,
        config_root: Path,
        secrets: SecretStore,
        postgres_host: str,
        postgres_port: int,
        s3_endpoint_url: str,
        s3_region: str = "us-east-1",
        lmtp_port: int = 24,
    ) -> None:
        self._config_root = config_root
        self._secrets = secrets
        self._postgres_host = postgres_host
        self._postgres_port = postgres_port
        self._s3_endpoint_url = s3_endpoint_url
        self._s3_region = s3_region
        self._lmtp_port = lmtp_port

    def render(
        self,
        *,
        environment_id: uuid.UUID,
        persistence: MailPersistence,
        identity: StalwartIdentity,
        recovery_endpoint: str,
        tls: StalwartTlsMaterial,
        relay: StalwartRelay,
    ) -> StalwartPlan:
        directory = self._config_root / environment_id.hex
        directory.mkdir(parents=True, exist_ok=True)
        config_path = directory / "config.json"
        plan_path = directory / "plan.ndjson"

        database_password = self._secrets.get(persistence.database_secret_ref)
        s3 = json.loads(self._secrets.get(persistence.s3_secret_ref))
        admin_reference = f"mail/{environment_id}/stalwart-admin"
        try:
            admin_password = self._secrets.get(admin_reference)
        except KeyError:
            admin_password = token_urlsafe(32)
            self._secrets.put(admin_reference, admin_password)

        _write(config_path, json.dumps(self._config(persistence), indent=2), 0o644)
        _write(
            plan_path,
            "\n".join(
                json.dumps(line, sort_keys=True)
                for line in self._plan(persistence, identity, relay=relay)
            )
            + "\n",
            0o644,
        )

        container_environment = {
            "STALWART_PG_PASSWORD": database_password,
            "STALWART_S3_ACCESS_KEY_ID": str(s3["access_key_id"]),
            "STALWART_S3_SECRET_KEY": str(s3["secret_access_key"]),
            "STALWART_ADMIN_PASSWORD": admin_password,
            "STALWART_RELAY_USERNAME": relay.username,
            relay.password_env: relay.password,
        }
        return StalwartPlan(
            config_path=str(config_path),
            plan_path=str(plan_path),
            config_ref=str(config_path),
            container_environment=container_environment,
            recovery_environment={
                **container_environment,
                "STALWART_RECOVERY_MODE": "1",
                "STALWART_RECOVERY_ADMIN": f"admin:{admin_password}",
                "STALWART_RECOVERY_MODE_BIND": "0.0.0.0",
                "STALWART_RECOVERY_MODE_PORT": "8080",
            },
            cli_environment={
                "STALWART_URL": recovery_endpoint,
                "STALWART_USER": "admin",
                "STALWART_PASSWORD": admin_password,
            },
            mounts=self._tls_mounts(tls),
        )

    @staticmethod
    def _tls_mounts(tls: StalwartTlsMaterial) -> dict[str, dict[str, str]]:
        return {
            tls.certificate_path: {
                "bind": f"{_TLS_MOUNT_DIR}/lmtp.pem",
                "mode": "ro",
            },
            tls.private_key_path: {
                "bind": f"{_TLS_MOUNT_DIR}/lmtp-key.pem",
                "mode": "ro",
            },
            tls.client_ca_path: {
                "bind": f"{_TLS_MOUNT_DIR}/client-ca.pem",
                "mode": "ro",
            },
        }

    def _config(self, persistence: MailPersistence) -> dict[str, object]:
        return {
            "@type": "PostgreSql",
            "host": self._postgres_host,
            "port": self._postgres_port,
            "database": persistence.database_name,
            "authUsername": persistence.database_name,
            "authSecret": {
                "@type": "EnvironmentVariable",
                "variableName": "STALWART_PG_PASSWORD",
            },
            "useTls": False,
            "poolMaxConnections": 4,
        }

    def _plan(
        self,
        persistence: MailPersistence,
        identity: StalwartIdentity,
        *,
        relay: StalwartRelay,
    ) -> list[dict[str, object]]:
        domain = identity.domain
        return [
            {
                "@type": "upsert",
                "object": "Certificate",
                "matchOn": ["certificate"],
                "value": {
                    "lmtp": {
                        "certificate": {
                            "@type": "File",
                            "filePath": f"{_TLS_MOUNT_DIR}/lmtp.pem",
                        },
                        "privateKey": {
                            "@type": "File",
                            "filePath": f"{_TLS_MOUNT_DIR}/lmtp-key.pem",
                        },
                    }
                },
            },
            {
                "@type": "upsert",
                "object": "Domain",
                "matchOn": ["name"],
                "value": {
                    "domain": {
                        "name": domain,
                        "description": "Rosalind mail domain",
                        "certificateManagement": {"@type": "Manual"},
                        "dkimManagement": {"@type": "Automatic"},
                        "dnsManagement": {"@type": "Manual"},
                        "subAddressing": {"@type": "Enabled"},
                        # Accept unknown local recipients so authenticated
                        # submissions can be relayed to the user's Stalwart via
                        # the smarthost (split delivery across per-user pods).
                        "allowRelaying": True,
                        "enable": True,
                    }
                },
            },
            {
                "@type": "update",
                "object": "SystemSettings",
                "value": {
                    "defaultHostname": domain,
                    "defaultDomainId": "#domain",
                },
            },
            {
                "@type": "update",
                "object": "BlobStore",
                "value": {
                    "@type": "S3",
                    "bucket": persistence.s3_bucket,
                    "region": {
                        "@type": "Custom",
                        "url": self._s3_endpoint_url,
                        "region": self._s3_region,
                    },
                    "accessKeyId": {
                        "@type": "EnvironmentVariable",
                        "variableName": "STALWART_S3_ACCESS_KEY_ID",
                    },
                    "secretKey": {
                        "@type": "EnvironmentVariable",
                        "variableName": "STALWART_S3_SECRET_KEY",
                    },
                    "sessionToken": {"@type": "None"},
                    "allowInvalidCerts": True,
                    "verifyAfterWrite": True,
                },
            },
            {"@type": "update", "object": "SearchStore", "value": {"@type": "Default"}},
            {"@type": "update", "object": "DnsResolver", "value": {"@type": "System"}},
            {
                "@type": "upsert",
                "object": "MtaRoute",
                "matchOn": ["name"],
                "value": {
                    "smarthost": {
                        "@type": "Relay",
                        "name": _SMARTHOST_ROUTE_NAME,
                        "host": relay.host,
                        "port": relay.port,
                        "protocol": "smtp",
                        "implicitTls": False,
                        "auth": {
                            "@type": "Basic",
                            "username": relay.username,
                            "secret": {
                                "@type": "EnvironmentVariable",
                                "variableName": relay.password_env,
                            },
                        },
                    }
                },
            },
            {
                "@type": "update",
                "object": "MtaOutboundStrategy",
                "value": {
                    # Authenticated submissions to another hosted user must use
                    # the remote queue and the smarthost; inbound local mail
                    # (LMTP/MX) must stay on the local queue.
                    "route": {
                        "match": {
                            "0": {
                                "if": (
                                    "source == 'authenticated' && "
                                    "is_local_domain(rcpt_domain)"
                                ),
                                "then": f"'{_SMARTHOST_ROUTE_NAME}'",
                            },
                            "1": {
                                "if": "is_local_domain(rcpt_domain)",
                                "then": "'local'",
                            },
                        },
                        "else": f"'{_SMARTHOST_ROUTE_NAME}'",
                    },
                    "schedule": {
                        # The schedule is evaluated before the message's
                        # authenticated flag is set, so it cannot distinguish
                        # submission from inbound mail. Keep all normal mail on
                        # the remote queue and let the source-aware route make
                        # the local-vs-smarthost decision at delivery time.
                        "match": {
                            "0": {"if": "source == 'dsn'", "then": "'dsn'"},
                            "1": {
                                "if": "source == 'report'",
                                "then": "'report'",
                            },
                        },
                        "else": "'remote'",
                    },
                },
            },
            {
                "@type": "update",
                "object": "MtaStageAuth",
                "value": {
                    "require": {"else": "local_port != 25 && protocol != 'lmtp'"}
                },
            },
            {
                "@type": "upsert",
                "object": "Account",
                "matchOn": ["name", "domainId"],
                "value": {
                    "admin": {
                        "@type": "User",
                        "name": "admin",
                        "domainId": "#domain",
                        "description": "Recovery administrator",
                        "roles": {"@type": "Admin"},
                        "permissions": {"@type": "Inherit"},
                    }
                },
            },
            {
                "@type": "upsert",
                "object": "Account",
                "matchOn": ["name", "domainId"],
                "value": {
                    "user": {
                        "@type": "User",
                        "name": identity.username,
                        "domainId": "#domain",
                        "description": "Rosalind account",
                        "roles": {"@type": "User"},
                        "permissions": {"@type": "Inherit"},
                    }
                },
            },
            {"@type": "update", "object": "SpamSettings", "value": {"enable": False}},
            {
                "@type": "upsert",
                "object": "NetworkListener",
                "matchOn": ["name"],
                "value": {
                    "http": {
                        "name": "http",
                        "protocol": "http",
                        "bind": {"0.0.0.0:8080": True},
                        "useTls": False,
                        "implicitTls": False,
                    }
                },
            },
            {
                "@type": "upsert",
                "object": "NetworkListener",
                "matchOn": ["name"],
                "value": {
                    "lmtp": {
                        "name": _LMTP_LISTENER_NAME,
                        "protocol": "lmtp",
                        "bind": {f"0.0.0.0:{self._lmtp_port}": True},
                        "useTls": True,
                        "implicitTls": True,
                        "tlsClientAuth": {
                            "@type": "Required",
                            "caCertificates": {
                                "@type": "File",
                                "filePath": f"{_TLS_MOUNT_DIR}/client-ca.pem",
                            },
                        },
                    }
                },
            },
            {
                "@type": "update",
                "object": "Http",
                "value": {
                    "usePermissiveCors": False,
                    "clientIpSource": "xForwardedFor",
                    "forwardedHops": 1,
                },
            },
            {
                "@type": "upsert",
                "object": "Directory",
                "matchOn": ["description"],
                "value": {
                    "directory": {
                        "@type": "Oidc",
                        "description": "Keycloak",
                        "issuerUrl": identity.issuer_url,
                        "claimUsername": identity.claim_username,
                        "usernameDomain": domain,
                        "acceptedAudiences": {identity.audience: True},
                        "unscopedTokens": "interoperable",
                        "skipAudienceValidation": False,
                        "allowIdTokenClaims": False,
                    }
                },
            },
            {
                "@type": "update",
                "object": "Authentication",
                "value": {"directoryId": "#directory"},
            },
        ]


def _write(path: Path, content: str, mode: int) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(content, encoding="utf-8")
    os.chmod(temporary, mode)
    os.replace(temporary, path)
