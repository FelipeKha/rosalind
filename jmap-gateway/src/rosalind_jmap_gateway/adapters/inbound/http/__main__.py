"""ASGI entry point for the JMAP gateway."""

from __future__ import annotations

import logging

import uvicorn

from rosalind_jmap_gateway.adapters.inbound.http.app import create_app
from rosalind_jmap_gateway.config import settings


def main() -> None:
    logging.basicConfig(level=settings.log_level.upper())
    uvicorn.run(create_app(settings), host=settings.host, port=settings.port)
