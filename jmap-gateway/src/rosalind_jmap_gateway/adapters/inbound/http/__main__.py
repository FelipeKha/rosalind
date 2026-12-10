"""ASGI entry point for the JMAP gateway.

Runs the public identity-bound listener, and the internal mTLS listener when a
server certificate is configured. Both run in one process/container so the
container's dynamic per-environment network attachments serve both.
"""

from __future__ import annotations

import asyncio
import logging
import ssl
from pathlib import Path

import uvicorn

from rosalind_jmap_gateway.adapters.inbound.http.app import create_app
from rosalind_jmap_gateway.config import settings
from rosalind_jmap_gateway.internal import create_internal_app


def _internal_server() -> uvicorn.Server:
    config = uvicorn.Config(
        create_internal_app(settings),
        host=settings.internal_host,
        port=settings.internal_port,
        ssl_certfile=settings.internal_tls_cert,
        ssl_keyfile=settings.internal_tls_key,
        ssl_ca_certs=settings.internal_tls_ca,
        ssl_cert_reqs=int(
            ssl.CERT_REQUIRED
            if settings.internal_require_client_cert
            else ssl.CERT_OPTIONAL
        ),
    )
    return uvicorn.Server(config)


def main() -> None:
    logging.basicConfig(level=settings.log_level.upper())
    public = uvicorn.Server(
        uvicorn.Config(create_app(settings), host=settings.host, port=settings.port)
    )
    if not _internal_tls_ready():
        public.run()
        return

    internal = _internal_server()
    asyncio.run(_serve(public, internal))


def _internal_tls_ready() -> bool:
    certificate = settings.internal_tls_cert
    key = settings.internal_tls_key
    if not (certificate and key):
        return False
    return Path(certificate).is_file() and Path(key).is_file()


async def _serve(*servers: uvicorn.Server) -> None:
    await asyncio.gather(*(server.serve() for server in servers))
