"""Authorize an MCP caller: token -> account -> active connector grant."""

from __future__ import annotations

import uuid

from rosalind_contracts import CONNECTOR_SCOPES
from rosalind_identity import AccountStatus, VerifiedToken

from rosalind_mcp.application.ports import AccountResolver, ConnectorGrantStore
from rosalind_mcp.domain.connector import ConnectorContext, ConnectorDenied

__all__ = ["ConnectorAuthorizer"]

_CONNECTION_NAMESPACE = uuid.UUID("6f9619ff-8b86-d011-b42d-00c04fc964ff")


class ConnectorAuthorizer:
    def __init__(
        self, *, accounts: AccountResolver, grants: ConnectorGrantStore
    ) -> None:
        self._accounts = accounts
        self._grants = grants

    def authorize(self, token: VerifiedToken) -> ConnectorContext:
        mail_address = token.preferred_username or token.email
        if mail_address is not None:
            mail_address = mail_address.strip().lower()
        account = self._accounts.resolve_or_provision(
            token.issuer,
            token.subject,
            mail_address=mail_address,
        )
        if account.status is not AccountStatus.ACTIVE:
            raise ConnectorDenied("account is not active")

        oauth_client_id = token.client_id or "unknown"
        connection_id = uuid.uuid5(
            _CONNECTION_NAMESPACE,
            f"{account.account_id}:{oauth_client_id}:{token.session_id or 'default'}",
        )
        token_scopes = frozenset(token.scopes) & CONNECTOR_SCOPES
        grant = self._grants.activate(
            connection_id=connection_id,
            account_id=account.account_id,
            keycloak_subject=token.subject,
            oauth_client_id=oauth_client_id,
            scopes=token_scopes,
        )
        if grant.status != "active":
            raise ConnectorDenied("connector grant is not active")

        effective = token_scopes & grant.granted_scopes
        return ConnectorContext(
            account_id=account.account_id,
            keycloak_subject=token.subject,
            connection_id=grant.connection_id,
            oauth_client_id=grant.oauth_client_id,
            scopes=frozenset(effective),
        )
