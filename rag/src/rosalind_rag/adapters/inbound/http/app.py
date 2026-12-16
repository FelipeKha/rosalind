"""FastAPI application factory for the RAG service."""

from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse

from rosalind_rag.adapters.inbound.http.deps import authenticate_request
from rosalind_rag.adapters.inbound.http.routes import answer, health, status
from rosalind_rag.application.answer import InvalidAnswerRequest
from rosalind_rag.application.ports import (
    LLMUnavailable,
    RetrievalForbidden,
    RetrievalUnavailable,
)
from rosalind_rag.config import settings
from rosalind_rag.logging import configure_logging


@asynccontextmanager
async def _lifespan(_: FastAPI) -> AsyncGenerator[None]:
    configure_logging(settings.log_level, settings.log_format)
    yield


def create_app() -> FastAPI:
    application = FastAPI(
        title="Rosalind RAG",
        version=settings.rag_service_version,
        lifespan=_lifespan,
    )
    application.include_router(health.router)
    application.include_router(
        answer.router, dependencies=[Depends(authenticate_request)]
    )
    application.include_router(
        status.router, dependencies=[Depends(authenticate_request)]
    )

    @application.exception_handler(InvalidAnswerRequest)
    async def _invalid(_: Request, exc: InvalidAnswerRequest) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={"detail": exc.message, "field": exc.field_name},
        )

    @application.exception_handler(RetrievalForbidden)
    async def _forbidden(_: Request, exc: RetrievalForbidden) -> JSONResponse:
        return JSONResponse(status_code=403, content={"detail": str(exc)})

    @application.exception_handler(RetrievalUnavailable)
    async def _retrieval(_: Request, exc: RetrievalUnavailable) -> JSONResponse:
        return JSONResponse(status_code=502, content={"detail": str(exc)})

    @application.exception_handler(LLMUnavailable)
    async def _llm(_: Request, exc: LLMUnavailable) -> JSONResponse:
        return JSONResponse(status_code=503, content={"detail": str(exc)})

    return application


app = create_app()
