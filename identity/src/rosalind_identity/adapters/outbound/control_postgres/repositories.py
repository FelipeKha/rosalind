"""Resolve validated identities and environments from the control schema.

The control plane owns ``control.accounts``, ``control.principals`` and
``control.environments`` (migrations live in the control-plane service).
This adapter uses narrow SQL so compute services need no import dependency on
that service. It stores no credentials: environment resolution returns a secret
reference, never a password.
"""

from __future__ import annotations

import uuid
from functools import lru_cache

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError

from rosalind_identity.domain.errors import (
    EnvironmentNotActiveError,
    EnvironmentNotFoundError,
    EnvironmentNotOwnedError,
    MailEnvironmentNotFoundError,
    MailEnvironmentNotReadyError,
)
from rosalind_identity.domain.models import (
    Account,
    AccountStatus,
    ResolvedEnvironment,
    ResolvedMailEnvironment,
    ServiceCredential,
    SourceCredential,
)

__all__ = [
    "ControlAccountRepository",
    "ControlEnvironmentRepository",
    "ControlMailEnvironmentRepository",
]

_SELECT_ACCOUNT = text(
    "SELECT a.account_id, a.status FROM control.accounts a "
    "JOIN control.principals p ON p.account_id = a.account_id "
    "WHERE p.issuer = :issuer AND p.subject = :subject"
)
_SELECT_ACCOUNT_BY_MAIL = text(
    "SELECT a.account_id, a.status FROM control.accounts a "
    "JOIN control.principals p ON p.account_id = a.account_id "
    "WHERE p.mail_address = :mail_address"
)
_INSERT_ACCOUNT = text(
    "INSERT INTO control.accounts (account_id, status, created_at) "
    "VALUES (:account_id, 'active', now())"
)
_INSERT_PRINCIPAL = text(
    "INSERT INTO control.principals "
    "(issuer, subject, account_id, mail_address, created_at) "
    "VALUES (:issuer, :subject, :account_id, :mail_address, now())"
)
_UPDATE_PRINCIPAL_MAIL_ADDRESS = text(
    "UPDATE control.principals SET mail_address = :mail_address "
    "WHERE issuer = :issuer AND subject = :subject AND mail_address IS NULL"
)
_SELECT_ENVIRONMENT = text(
    "SELECT environment_id, user_id, deployment_type, database_name, "
    "credentials_secret_ref, status "
    "FROM control.environments WHERE environment_id = :environment_id"
)
_SELECT_DEFAULT_ENVIRONMENT = text(
    "SELECT environment_id, user_id, deployment_type, database_name, "
    "credentials_secret_ref, status "
    "FROM control.environments "
    "WHERE user_id = :account_id AND status = 'active' "
    "ORDER BY created_at LIMIT 1"
)
_SELECT_SERVICE_CREDENTIAL = text(
    "SELECT role_name, secret_ref "
    "FROM control.environment_service_credentials "
    "WHERE environment_id = :environment_id AND service = :service"
)
_SELECT_SOURCE_CREDENTIAL = text(
    "SELECT mailbox_address, secret_ref "
    "FROM control.source_credentials "
    "WHERE account_id = :account_id AND status = 'active' "
    "ORDER BY created_at DESC LIMIT 1"
)
_SELECT_MAIL_ENVIRONMENT = text(
    "SELECT environment_id, status, private_endpoint "
    "FROM control.mail_environments "
    "WHERE account_id = :account_id AND status <> 'deleted' "
    "ORDER BY created_at DESC LIMIT 1"
)


@lru_cache(maxsize=32)
def _engine_for_url(control_database_url: str) -> Engine:
    return create_engine(control_database_url, pool_pre_ping=True)


def _account_status(value: object) -> AccountStatus:
    try:
        return AccountStatus(str(value))
    except ValueError:
        return AccountStatus.SUSPENDED


class ControlAccountRepository:
    """Map ``(issuer, subject)`` to an internal account, optionally creating it."""

    def __init__(
        self,
        *,
        control_database_url: str,
        engine: Engine | None = None,
        provision: bool = True,
        dev_issuer: str = "local",
        dev_account_id: uuid.UUID | None = None,
    ) -> None:
        self._engine = engine or _engine_for_url(control_database_url)
        self._provision = provision
        self._dev_issuer = dev_issuer
        self._dev_account_id = dev_account_id

    def resolve(self, issuer: str, subject: str) -> uuid.UUID:
        return self.resolve_or_provision(issuer, subject).account_id

    def resolve_or_provision(
        self, issuer: str, subject: str, mail_address: str | None = None
    ) -> Account:
        mail_address = (
            mail_address.strip().lower() if mail_address is not None else None
        )
        if issuer == self._dev_issuer and self._dev_account_id is not None:
            return Account(account_id=self._dev_account_id, status=AccountStatus.ACTIVE)

        existing = self.get(issuer, subject)
        if existing is not None:
            if mail_address:
                self._store_mail_address(issuer, subject, mail_address)
            return existing
        if not self._provision:
            raise LookupError(f"no account for issuer={issuer!r}")

        account_id = uuid.uuid4()
        try:
            with self._engine.begin() as connection:
                connection.execute(_INSERT_ACCOUNT, {"account_id": account_id})
                connection.execute(
                    _INSERT_PRINCIPAL,
                    {
                        "issuer": issuer,
                        "subject": subject,
                        "account_id": account_id,
                        "mail_address": mail_address,
                    },
                )
        except IntegrityError:
            raced = self.get(issuer, subject)
            if raced is None:
                raise
            return raced
        return Account(account_id=account_id, status=AccountStatus.ACTIVE)

    def _store_mail_address(self, issuer: str, subject: str, mail_address: str) -> None:
        with self._engine.begin() as connection:
            connection.execute(
                _UPDATE_PRINCIPAL_MAIL_ADDRESS,
                {
                    "issuer": issuer,
                    "subject": subject,
                    "mail_address": mail_address,
                },
            )

    def resolve_by_mail_address(self, mail_address: str) -> Account | None:
        """Return the account whose provisioned mailbox matches, if any.

        Mailbox addresses are provisioning metadata, not identity: this is used
        only to route a trusted server-side connector request, never to merge or
        identify accounts.
        """
        normalized = mail_address.strip().lower()
        with self._engine.connect() as connection:
            row = connection.execute(
                _SELECT_ACCOUNT_BY_MAIL, {"mail_address": normalized}
            ).first()
        if row is None:
            return None
        return Account(account_id=row[0], status=_account_status(row[1]))

    def get(self, issuer: str, subject: str) -> Account | None:
        with self._engine.connect() as connection:
            row = connection.execute(
                _SELECT_ACCOUNT, {"issuer": issuer, "subject": subject}
            ).first()
        if row is None:
            return None
        return Account(account_id=row[0], status=_account_status(row[1]))


class ControlEnvironmentRepository:
    """Resolve an account's active environment, verifying ownership."""

    def __init__(
        self,
        *,
        control_database_url: str,
        engine: Engine | None = None,
    ) -> None:
        self._engine = engine or _engine_for_url(control_database_url)

    def resolve_active_database(self, environment_id: uuid.UUID) -> str:
        """Return an active environment's database locator.

        Used by trusted workers that receive an environment id from durable
        orchestration. The id is treated as a lookup key: active status is
        re-checked here, never assumed from the event payload.
        """
        row = self._by_id(environment_id)
        if row is None:
            raise EnvironmentNotFoundError(str(environment_id))
        if row["status"] != "active":
            raise EnvironmentNotActiveError(str(environment_id))
        return str(row["database_name"])

    def resolve_for_account(
        self,
        account_id: uuid.UUID,
        requested_environment_id: uuid.UUID | None = None,
    ) -> ResolvedEnvironment:
        if requested_environment_id is not None:
            row = self._by_id(requested_environment_id)
            if row is None:
                raise EnvironmentNotFoundError(str(requested_environment_id))
            if row["user_id"] != account_id:
                raise EnvironmentNotOwnedError(str(requested_environment_id))
            if row["status"] != "active":
                raise EnvironmentNotActiveError(str(requested_environment_id))
        else:
            row = self._default_for(account_id)
            if row is None:
                raise EnvironmentNotFoundError(str(account_id))

        return ResolvedEnvironment(
            environment_id=uuid.UUID(str(row["environment_id"])),
            deployment_type=str(row["deployment_type"]),
            database_locator=str(row["database_name"]),
            secret_ref=str(row["credentials_secret_ref"]),
        )

    def resolve_service_credential(
        self, environment_id: uuid.UUID, service: str
    ) -> ServiceCredential | None:
        """Return the least-privilege role for a service, if provisioned."""
        with self._engine.connect() as connection:
            row = (
                connection.execute(
                    _SELECT_SERVICE_CREDENTIAL,
                    {"environment_id": environment_id, "service": service},
                )
                .mappings()
                .first()
            )
        if row is None:
            return None
        return ServiceCredential(
            role_name=str(row["role_name"]),
            secret_ref=str(row["secret_ref"]),
        )

    def resolve_source_credential(
        self, account_id: uuid.UUID
    ) -> SourceCredential | None:
        """Return the active per-source JMAP credential reference, if any.

        The credential is account-scoped (one mailbox per account); the source
        worker's data-environment id is not the mail-environment id.
        """
        with self._engine.connect() as connection:
            row = (
                connection.execute(
                    _SELECT_SOURCE_CREDENTIAL, {"account_id": account_id}
                )
                .mappings()
                .first()
            )
        if row is None:
            return None
        return SourceCredential(
            mailbox_address=str(row["mailbox_address"]),
            secret_ref=str(row["secret_ref"]),
        )

    def _by_id(self, environment_id: uuid.UUID) -> dict[str, object] | None:
        with self._engine.connect() as connection:
            row = (
                connection.execute(
                    _SELECT_ENVIRONMENT, {"environment_id": environment_id}
                )
                .mappings()
                .first()
            )
        return dict(row) if row is not None else None

    def _default_for(self, account_id: uuid.UUID) -> dict[str, object] | None:
        with self._engine.connect() as connection:
            row = (
                connection.execute(
                    _SELECT_DEFAULT_ENVIRONMENT, {"account_id": account_id}
                )
                .mappings()
                .first()
            )
        return dict(row) if row is not None else None


class ControlMailEnvironmentRepository:
    """Resolve an account's routable mail environment, failing closed."""

    def __init__(
        self,
        *,
        control_database_url: str,
        engine: Engine | None = None,
    ) -> None:
        self._engine = engine or _engine_for_url(control_database_url)

    def resolve_ready(self, account_id: uuid.UUID) -> ResolvedMailEnvironment:
        with self._engine.connect() as connection:
            row = (
                connection.execute(_SELECT_MAIL_ENVIRONMENT, {"account_id": account_id})
                .mappings()
                .first()
            )
        if row is None:
            raise MailEnvironmentNotFoundError(str(account_id))

        status = str(row["status"])
        endpoint = row["private_endpoint"]
        if status != "ready" or not endpoint:
            raise MailEnvironmentNotReadyError(f"mail environment is {status}")
        return ResolvedMailEnvironment(
            environment_id=uuid.UUID(str(row["environment_id"])),
            private_endpoint=str(endpoint),
            status=status,
        )
