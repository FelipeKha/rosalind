"""Composition root and authentication dependency.

Concrete adapters are wired to ports only here and in ``get_search_service``.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from rosalind_identity import AuthenticationError
from rosalind_identity.adapters.outbound.control_postgres import (
    ControlAccountRepository,
    ControlEnvironmentRepository,
)
from rosalind_identity.adapters.outbound.oidc import OIDCJWKSVerifier
from rosalind_identity.application.authenticator import Authenticator

from rosalind_retrieval.adapters.outbound.control.engine_registry import (
    EngineRegistry,
)
from rosalind_retrieval.adapters.outbound.control.environments import (
    ControlEnvironmentResolver,
)
from rosalind_retrieval.adapters.outbound.embedding import build_embedder
from rosalind_retrieval.adapters.outbound.persistence.uow import (
    SqlUnitOfWorkFactory,
)
from rosalind_retrieval.adapters.outbound.rerank import build_reranker
from rosalind_retrieval.application.ports import TokenVerifier, VerifiedToken
from rosalind_retrieval.application.search import SearchConfig, SearchService
from rosalind_retrieval.config import Settings, settings

__all__ = [
    "PUBLIC_PATHS",
    "authenticate_request",
    "get_search_service",
    "get_settings",
    "get_verified_token",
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
def get_search_service() -> SearchService:
    current = get_settings()
    registry = EngineRegistry(
        pool_size=current.engine_pool_size,
        max_overflow=current.engine_max_overflow,
        max_environments=current.engine_max_environments,
    )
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
        environment_resolver=ControlEnvironmentResolver(
            control_database_url=current.control_database_url,
            database_admin_url=current.database_admin_url,
        ),
        uow_factory=SqlUnitOfWorkFactory(registry),
        embedder=build_embedder(current),
        reranker=build_reranker(current),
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
