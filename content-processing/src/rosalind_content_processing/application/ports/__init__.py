"""Application ports."""

from __future__ import annotations

from rosalind_content_processing.application.ports.environments import (
    DataEnvironment,
    EnvironmentResolver,
)
from rosalind_content_processing.application.ports.extraction import (
    ContentUnitOfWork,
    EmailContext,
    EmailContextPort,
    ExtractionPort,
    OutboxPort,
    ProfilePort,
    RunState,
)
from rosalind_content_processing.application.ports.html import HtmlParser
from rosalind_content_processing.application.ports.mime_parser import MimeParser
from rosalind_content_processing.application.ports.raw_message import RawMessageReader

__all__ = [
    "ContentUnitOfWork",
    "DataEnvironment",
    "EmailContext",
    "EmailContextPort",
    "EnvironmentResolver",
    "ExtractionPort",
    "HtmlParser",
    "MimeParser",
    "OutboxPort",
    "ProfilePort",
    "RawMessageReader",
    "RunState",
]
