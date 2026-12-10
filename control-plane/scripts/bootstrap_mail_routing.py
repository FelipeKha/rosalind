"""Seed the routing projection and provision the read-only Postfix role.

Runs after ``alembic upgrade head``. It is idempotent: the role is created or
updated, grants are re-applied, and the hosted domain is upserted.

This script uses the control-plane writer connection because it needs DDL
privileges. Postfix itself only ever receives the least-privilege DSN.
"""

from __future__ import annotations

import re
from pathlib import Path

from sqlalchemy import create_engine, text

from rosalind_control_plane.adapters.outbound.file_mail_pki import (
    FileMailCertificateAuthority,
)
from rosalind_control_plane.config import settings

_ROLE = re.compile(r"^[a-z][a-z0-9_]{0,62}$")


def main() -> int:
    role = settings.mail_routing_user
    if _ROLE.match(role) is None:
        raise SystemExit(f"invalid routing role name {role!r}")

    ca = FileMailCertificateAuthority(
        root=Path(settings.mail_pki_root),
        valid_days=settings.mail_certificate_valid_days,
        renew_before_days=settings.mail_certificate_renew_before_days,
    )
    # The shared ingress client certificate is used to verify LMTP mTLS, so it
    # must exist before Postfix ingress starts.
    ca.ensure_client_certificate(common_name=settings.mail_ingress_certificate_name)
    # The source-integration worker presents this client certificate to the
    # internal JMAP listener, which serves this server certificate over mTLS.
    ca.ensure_client_certificate(
        common_name=settings.source_integration_certificate_name
    )
    ca.ensure_service_certificate(
        common_name=settings.mail_internal_certificate_name,
        dns_names=("jmap-gateway", "localhost"),
        ip_addresses=("127.0.0.1",),
    )

    engine = create_engine(settings.control_database_url)
    password = settings.mail_routing_password.replace("'", "''")
    try:
        with engine.begin() as connection:
            exists = connection.execute(
                text("SELECT 1 FROM pg_roles WHERE rolname = :name"),
                {"name": role},
            ).scalar()
            if exists:
                connection.execute(
                    text(f"ALTER ROLE \"{role}\" WITH LOGIN PASSWORD '{password}'")
                )
            else:
                connection.execute(
                    text(f"CREATE ROLE \"{role}\" WITH LOGIN PASSWORD '{password}'")
                )
            connection.execute(
                text(f'GRANT USAGE ON SCHEMA "mail_routing" TO "{role}"')
            )
            connection.execute(
                text(f'GRANT SELECT ON ALL TABLES IN SCHEMA "mail_routing" TO "{role}"')
            )
            connection.execute(text(f'GRANT USAGE ON SCHEMA "control" TO "{role}"'))
            connection.execute(
                text(f'GRANT SELECT ON "control"."mail_relay_credentials" TO "{role}"')
            )
            connection.execute(
                text(
                    "INSERT INTO mail_routing.domains (domain, status) "
                    "VALUES (:domain, 'active') "
                    "ON CONFLICT (domain) DO UPDATE SET status = 'active', "
                    "updated_at = now()"
                ),
                {"domain": settings.mail_domain.lower()},
            )
    finally:
        engine.dispose()

    print(f"mail routing role {role} ready for {settings.mail_domain}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
