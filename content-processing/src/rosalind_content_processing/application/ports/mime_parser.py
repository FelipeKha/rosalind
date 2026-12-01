"""MIME parser port."""

from __future__ import annotations

from typing import Protocol

from rosalind_content_processing.domain.mime import ParsedMime


class MimeParser(Protocol):
    version: str

    def parse(self, raw: bytes) -> ParsedMime: ...
