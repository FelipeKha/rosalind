"""HTML-to-text parser port."""

from __future__ import annotations

from typing import Protocol

from rosalind_content_processing.domain.html import HtmlDocument


class HtmlParser(Protocol):
    version: str

    def parse(self, html: str) -> HtmlDocument: ...
