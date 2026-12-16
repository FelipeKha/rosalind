"""Composition root and authentication dependency for the RAG service."""

from __future__ import annotations

from functools import lru_cache
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from rosalind_identity.adapters.outbound.oidc import OIDCJWKSVerifier

from rosalind_rag.adapters.outbound.llm.ollama import OllamaChatLLM
from rosalind_rag.adapters.outbound.retrieval.http import HttpRetrievalClient
from rosalind_rag.application.answer import AnswerConfig, AnswerService
from rosalind_rag.application.ports import (
    LLMStatusProvider,
    TokenVerifier,
    VerifiedToken,
)
from rosalind_rag.config import Settings, settings

__all__ = [
    "PUBLIC_PATHS",
    "authenticate_request",
    "get_answer_service",
    "get_bearer_token",
    "get_llm",
    "get_llm_status_provider",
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
def get_llm() -> OllamaChatLLM:
    current = get_settings()
    return OllamaChatLLM(
        base_url=current.llm_base_url,
        model=current.llm_model,
        api_key=current.llm_api_key,
        timeout=current.llm_timeout_seconds,
        max_tokens=current.llm_max_tokens,
        temperature=current.llm_temperature,
    )


@lru_cache(maxsize=1)
def get_llm_status_provider() -> LLMStatusProvider:
    return get_llm()


@lru_cache(maxsize=1)
def get_answer_service() -> AnswerService:
    current = get_settings()
    return AnswerService(
        config=AnswerConfig(
            max_context_tokens=current.max_context_tokens,
            max_limit=current.max_limit,
            max_query_chars=current.max_query_chars,
        ),
        retrieval=HttpRetrievalClient(
            base_url=current.retrieval_url,
            timeout=current.retrieval_timeout_seconds,
        ),
        llm=get_llm(),
    )


def authenticate_request(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
    verifier: Annotated[TokenVerifier, Depends(get_verifier)],
) -> None:
    """Authenticate every non-public request before the route runs."""
    if request.url.path in PUBLIC_PATHS:
        return

    if not get_settings().auth_enabled:
        request.state.verified_token = VerifiedToken(
            issuer="local", subject="anonymous"
        )
        request.state.raw_token = ""
        return

    token = credentials.credentials if credentials is not None else None
    verified = verifier.verify(token) if token is not None else None
    if verified is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if get_settings().enforce_scopes and "rag:query" not in verified.scopes:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )

    request.state.verified_token = verified
    request.state.raw_token = token


def get_verified_token(request: Request) -> VerifiedToken:
    verified = getattr(request.state, "verified_token", None)
    if not isinstance(verified, VerifiedToken):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return verified


def get_bearer_token(request: Request) -> str:
    if not get_settings().auth_enabled:
        return ""

    token = getattr(request.state, "raw_token", None)
    if not isinstance(token, str) or not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return token


RawTokenDep = Annotated[str, Depends(get_bearer_token)]
VerifiedTokenDep = Annotated[VerifiedToken, Depends(get_verified_token)]
