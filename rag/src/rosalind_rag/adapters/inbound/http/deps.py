"""Composition root and authentication dependency for the RAG service."""

from __future__ import annotations

from functools import lru_cache
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from rosalind_identity.adapters.outbound.oidc import OIDCJWKSVerifier

from rosalind_rag.adapters.outbound.llm.ollama import OllamaChatLLM
from rosalind_rag.adapters.outbound.retrieval.http import HttpRetrievalClient
from rosalind_rag.application.answer import AnswerConfig, AnswerService
from rosalind_rag.application.ports import TokenVerifier, VerifiedToken
from rosalind_rag.config import Settings, settings

__all__ = [
    "get_answer_service",
    "get_bearer_token",
    "get_settings",
    "get_verified_token",
]

bearer_scheme = HTTPBearer(auto_error=False)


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
        llm=OllamaChatLLM(
            base_url=current.llm_base_url,
            model=current.llm_model,
            api_key=current.llm_api_key,
            timeout=current.llm_timeout_seconds,
            max_tokens=current.llm_max_tokens,
            temperature=current.llm_temperature,
        ),
    )


def get_verified_token(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
    verifier: Annotated[TokenVerifier, Depends(get_verifier)],
) -> tuple[str, VerifiedToken]:
    if not get_settings().auth_enabled:
        return "", VerifiedToken(issuer="local", subject="anonymous")

    token = credentials.credentials if credentials is not None else None
    verified = verifier.verify(token) if token is not None else None
    if token is None or verified is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return token, verified


def get_bearer_token(
    result: Annotated[tuple[str, VerifiedToken], Depends(get_verified_token)],
) -> str:
    return result[0]


RawTokenDep = Annotated[str, Depends(get_bearer_token)]
