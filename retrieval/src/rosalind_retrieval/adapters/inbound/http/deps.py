"""Composition root and authentication dependency.

Concrete adapters are wired to ports only here and in ``get_search_service``.
"""

from __future__ import annotations

import time
import uuid
from functools import lru_cache
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from rosalind_contracts import (
    CONNECTOR_SCOPES,
    INTERNAL_CONTEXT_HEADER,
    InternalContext,
)
from rosalind_identity import AuthenticationError
from rosalind_identity.adapters.outbound.control_postgres import (
    ControlAccountRepository,
    ControlEnvironmentRepository,
)
from rosalind_identity.adapters.outbound.oidc import OIDCJWKSVerifier
from rosalind_identity.application.authenticator import Authenticator

from rosalind_retrieval.adapters.outbound.auth.internal import (
    InternalAssertionError,
    InternalAssertionVerifier,
)
from rosalind_retrieval.adapters.outbound.control.engine_registry import (
    EngineRegistry,
)
from rosalind_retrieval.adapters.outbound.control.environments import (
    ControlEnvironmentResolver,
)
from rosalind_retrieval.adapters.outbound.control.grants import (
    ControlConnectorGrantChecker,
)
from rosalind_retrieval.adapters.outbound.embedding import build_embedder
from rosalind_retrieval.adapters.outbound.persistence.ingestion_status import (
    SqlIngestionStatusReader,
)
from rosalind_retrieval.adapters.outbound.persistence.uow import (
    SqlUnitOfWorkFactory,
)
from rosalind_retrieval.adapters.outbound.rerank import build_reranker
from rosalind_retrieval.application.email import (
    EmailContentConfig,
    EmailContentService,
)
from rosalind_retrieval.application.ingestion import IngestionStatusService
from rosalind_retrieval.application.ports import TokenVerifier, VerifiedToken
from rosalind_retrieval.application.search import SearchConfig, SearchService
from rosalind_retrieval.config import Settings, settings

__all__ = [
    "PUBLIC_PATHS",
    "authenticate_request",
    "get_email_content_service",
    "get_ingestion_status_service",
    "get_internal_context",
    "get_search_service",
    "get_settings",
    "get_verified_token",
    "require_internal_context",
    "require_scope",
]

bearer_scheme = HTTPBearer(auto_error=False)

# Default-deny: every route is authenticated unless its path is listed here.
PUBLIC_PATHS = frozenset(
    {"/health", "/openapi.json", "/docs", "/redoc", "/docs/oauth2-redirect"}
)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    settings.validate_budgets()
    return settings


@lru_cache(maxsize=1)
def get_verifier() -> TokenVerifier:
    current = get_settings()
    issuer = f"{current.keycloak_url.rstrip('/')}/realms/{current.keycloak_realm}"
    return OIDCJWKSVerifier(
        issuer=issuer,
        audience=current.keycloak_audience,
    )


@lru_cache(maxsize=1)
def get_account_repository() -> ControlAccountRepository:
    current = get_settings()
    return ControlAccountRepository(
        control_database_url=current.control_database_url,
        dev_account_id=current.dev_account_id,
    )


@lru_cache(maxsize=1)
def get_environment_repository() -> ControlEnvironmentRepository:
    return ControlEnvironmentRepository(
        control_database_url=get_settings().control_database_url
    )


@lru_cache(maxsize=1)
def get_authenticator() -> Authenticator:
    return Authenticator(
        verifier=get_verifier(),
        accounts=get_account_repository(),
        environments=get_environment_repository(),
    )


@lru_cache(maxsize=1)
def get_workload_verifier() -> TokenVerifier:
    current = get_settings()
    issuer = f"{current.keycloak_url.rstrip('/')}/realms/{current.keycloak_realm}"
    return OIDCJWKSVerifier(
        issuer=issuer,
        audience=current.workload_audience,
    )


@lru_cache(maxsize=1)
def get_internal_assertion_verifier() -> InternalAssertionVerifier:
    current = get_settings()
    return InternalAssertionVerifier(
        issuer=current.internal_issuer,
        audience=current.internal_audience,
        public_key_path=current.internal_public_key_path or None,
        leeway_seconds=current.internal_leeway_seconds,
        max_ttl_seconds=current.internal_max_ttl_seconds,
    )


@lru_cache(maxsize=1)
def get_connector_grant_checker() -> ControlConnectorGrantChecker:
    return ControlConnectorGrantChecker(get_settings().control_database_url)


@lru_cache(maxsize=1)
def get_engine_registry() -> EngineRegistry:
    current = get_settings()
    return EngineRegistry(
        pool_size=current.engine_pool_size,
        max_overflow=current.engine_max_overflow,
        max_environments=current.engine_max_environments,
        statement_timeout_ms=current.statement_timeout_ms,
    )


@lru_cache(maxsize=1)
def get_environment_resolver() -> ControlEnvironmentResolver:
    current = get_settings()
    return ControlEnvironmentResolver(
        control_database_url=current.control_database_url,
        database_admin_url=current.database_admin_url,
        database_credential_mode=current.database_credential_mode,
        database_host=current.database_host,
        database_port=current.database_port,
        database_sslmode=current.database_sslmode,
        secret_root=current.secret_root,
        connect_timeout_seconds=current.connect_timeout_seconds,
    )


@lru_cache(maxsize=1)
def get_search_service() -> SearchService:
    current = get_settings()
    config = SearchConfig(
        max_limit=current.max_limit,
        lexical_k=current.lexical_k,
        semantic_k=current.semantic_k,
        fused_k=current.fused_k,
        window_k=current.window_k,
        rrf_k=current.rrf_k,
        lexical_weight=current.lexical_weight,
        semantic_weight=current.semantic_weight,
        max_chunks_per_item=current.max_chunks_per_item,
        snippet_max_chars=current.snippet_max_chars,
        max_query_chars=current.max_query_chars,
        index_version=current.retrieval_service_version,
        embedding_model_id=current.embedding_model_id,
        embedding_dimensions=current.embedding_dimensions,
        reranker=current.reranker or None,
        rerank_k=current.rerank_k,
        rerank_max_input_tokens=current.rerank_max_input_tokens,
    )
    return SearchService(
        config=config,
        principal_resolver=get_account_repository(),
        environment_resolver=get_environment_resolver(),
        uow_factory=SqlUnitOfWorkFactory(get_engine_registry()),
        embedder=build_embedder(current),
        reranker=build_reranker(current),
    )


@lru_cache(maxsize=1)
def get_email_content_service() -> EmailContentService:
    current = get_settings()
    return EmailContentService(
        config=EmailContentConfig(max_chars=current.get_email_max_chars),
        environment_resolver=get_environment_resolver(),
        uow_factory=SqlUnitOfWorkFactory(get_engine_registry()),
    )


@lru_cache(maxsize=1)
def get_ingestion_status_service() -> IngestionStatusService:
    return IngestionStatusService(
        principal_resolver=get_account_repository(),
        environment_resolver=get_environment_resolver(),
        reader=SqlIngestionStatusReader(get_engine_registry()),
    )


def authenticate_request(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
    authenticator: Annotated[Authenticator, Depends(get_authenticator)],
) -> None:
    """Authenticate every non-public request before the route runs."""
    if request.url.path in PUBLIC_PATHS:
        return

    if not get_settings().auth_enabled:
        request.state.verified_token = VerifiedToken(
            issuer="local", subject="anonymous"
        )
        return

    token = credentials.credentials if credentials is not None else None
    required_scope = "retrieval:search" if get_settings().enforce_scopes else None
    try:
        principal = authenticator.authenticate(token, required_scope=required_scope)
    except AuthenticationError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    request.state.verified_token = VerifiedToken(
        issuer=principal.issuer,
        subject=principal.subject,
        client_id=principal.client_id,
        scopes=principal.scopes,
    )


def get_verified_token(request: Request) -> VerifiedToken:
    verified = getattr(request.state, "verified_token", None)
    if not isinstance(verified, VerifiedToken):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return verified


VerifiedTokenDep = Annotated[VerifiedToken, Depends(get_verified_token)]


def _dev_internal_context(current: Settings) -> InternalContext:
    now = int(time.time())
    account_id = current.dev_account_id or uuid.uuid4()
    return InternalContext(
        account_id=str(account_id),
        keycloak_subject="anonymous",
        connection_id=str(uuid.uuid4()),
        oauth_client_id="local-dev",
        scopes=CONNECTOR_SCOPES,
        request_id=str(uuid.uuid4()),
        issued_at=now,
        expires_at=now + 60,
    )


def require_internal_context(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
) -> InternalContext:
    """Validate a workload token and the signed user/grant context."""
    current = get_settings()
    if not current.internal_auth_enabled:
        context = _dev_internal_context(current)
        request.state.internal_context = context
        return context

    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if get_workload_verifier().verify(credentials.credentials) is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate workload credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )

    raw_context = request.headers.get(INTERNAL_CONTEXT_HEADER)
    if not raw_context:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing internal context",
        )
    try:
        context = get_internal_assertion_verifier().verify(raw_context)
    except InternalAssertionError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate internal context",
        ) from exc

    if current.enforce_connector_grant:
        try:
            active = get_connector_grant_checker().is_active(
                context.connection_uuid, context.account_uuid
            )
        except Exception as exc:  # noqa: BLE001 - fail closed on registry errors
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Connector authorization is unavailable",
            ) from exc
        if not active:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Connector grant is not active",
            )

    request.state.internal_context = context
    return context


def get_internal_context(request: Request) -> InternalContext:
    context = getattr(request.state, "internal_context", None)
    if not isinstance(context, InternalContext):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate internal context",
        )
    return context


InternalContextDep = Annotated[InternalContext, Depends(get_internal_context)]


def require_scope(context: InternalContext, scope: str) -> None:
    if not context.has_scope(scope):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Insufficient scope",
            headers={
                "WWW-Authenticate": (
                    f'Bearer error="insufficient_scope", scope="{scope}"'
                )
            },
        )
