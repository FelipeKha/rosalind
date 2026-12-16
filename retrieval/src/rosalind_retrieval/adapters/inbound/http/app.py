"""FastAPI application factory for the retrieval service."""

from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse

from rosalind_retrieval.adapters.inbound.http.deps import (
    authenticate_request,
    require_internal_context,
)
from rosalind_retrieval.adapters.inbound.http.routes import (
    health,
    ingestion,
    internal,
    search,
)
from rosalind_retrieval.adapters.outbound.control.environments import (
    EnvironmentCredentialError,
    EnvironmentNotFoundError,
)
from rosalind_retrieval.application.cursor import CursorError
from rosalind_retrieval.config import settings
from rosalind_retrieval.domain.search import InvalidSearchRequest
from rosalind_retrieval.logging import configure_logging


@asynccontextmanager
async def _lifespan(_: FastAPI) -> AsyncGenerator[None]:
    configure_logging(settings.log_level, settings.log_format)
    yield


def create_app() -> FastAPI:
    application = FastAPI(
        title="Rosalind Retrieval",
        version=settings.retrieval_service_version,
        lifespan=_lifespan,
    )
    application.include_router(health.router)
    application.include_router(
        search.router, dependencies=[Depends(authenticate_request)]
    )
    application.include_router(
        ingestion.router, dependencies=[Depends(authenticate_request)]
    )
    application.include_router(
        internal.router, dependencies=[Depends(require_internal_context)]
    )

    @application.exception_handler(InvalidSearchRequest)
    async def _invalid(_: Request, exc: InvalidSearchRequest) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={
                "detail": exc.message,
                "field": exc.field_name,
                "hint": exc.hint,
            },
        )

    @application.exception_handler(CursorError)
    async def _cursor(_: Request, exc: CursorError) -> JSONResponse:
        return JSONResponse(status_code=422, content={"detail": str(exc)})

    @application.exception_handler(EnvironmentNotFoundError)
    async def _environment(_: Request, exc: EnvironmentNotFoundError) -> JSONResponse:
        return JSONResponse(
            status_code=403,
            content={"detail": "No active data environment for this account"},
        )

    @application.exception_handler(EnvironmentCredentialError)
    async def _credential(_: Request, exc: EnvironmentCredentialError) -> JSONResponse:
        return JSONResponse(
            status_code=503,
            content={"detail": "The data environment is not available"},
        )

    return application


app = create_app()
