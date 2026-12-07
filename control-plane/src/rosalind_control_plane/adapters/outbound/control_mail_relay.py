"""Control-plane-backed submission credentials for Stalwart environments.

The plaintext password is returned to the caller once (to hand to the
environment) and never stored. Only a salted ``{SSHA256}`` verifier is kept for
the egress SASL backend, which reads the table through a least-privilege role.
"""

from __future__ import annotations

import base64
import hashlib
import os
import uuid
from secrets import token_urlsafe

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from rosalind_control_plane.adapters.outbound.persistence.models import (
    MailRelayCredential as MailRelayCredentialRow,
)
from rosalind_control_plane.application.ports.mail_relay import RelayCredentials
from rosalind_control_plane.application.ports.secrets import SecretStore

__all__ = ["ControlMailRelayCredentials", "verifier_for"]


def verifier_for(password: str) -> str:
    """Return a Dovecot/Cyrus-compatible ``{SSHA256}`` verifier."""
    salt = os.urandom(16)
    digest = hashlib.sha256(password.encode("utf-8") + salt).digest()
    return "{SSHA256}" + base64.b64encode(digest + salt).decode("ascii")


def _username(environment_id: uuid.UUID) -> str:
    return f"relay-{environment_id.hex}"


class ControlMailRelayCredentials:
    def __init__(
        self,
        control_database_url: str,
        *,
        secrets: SecretStore,
        engine: Engine | None = None,
    ) -> None:
        self._engine = engine or create_engine(control_database_url, pool_pre_ping=True)
        self._secrets = secrets

    def ensure(self, *, environment_id: uuid.UUID) -> RelayCredentials:
        username = _username(environment_id)
        reference = f"mail/{environment_id}/relay-password"
        try:
            password = self._secrets.get(reference)
        except KeyError:
            password = token_urlsafe(32)
            self._secrets.put(reference, password)

        with Session(self._engine) as session:
            row = session.get(MailRelayCredentialRow, environment_id)
            if row is not None and row.status == "active" and row.username == username:
                return RelayCredentials(username=username, password=password)
            if row is None:
                row = MailRelayCredentialRow(
                    environment_id=environment_id,
                    username=username,
                    password_verifier=verifier_for(password),
                    status="active",
                )
                session.add(row)
            else:
                row.username = username
                row.password_verifier = verifier_for(password)
                row.status = "active"
            session.commit()
        return RelayCredentials(username=username, password=password)

    def revoke(self, *, environment_id: uuid.UUID) -> None:
        with Session(self._engine) as session:
            row = session.get(MailRelayCredentialRow, environment_id)
            if row is not None:
                row.status = "revoked"
                session.commit()
        self._secrets.delete(f"mail/{environment_id}/relay-password")
