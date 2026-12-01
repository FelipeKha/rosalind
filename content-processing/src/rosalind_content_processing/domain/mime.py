"""Provider-neutral parsed MIME structure."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class ParseWarning:
    code: str
    detail: str


@dataclass(frozen=True, slots=True)
class ParsedAttachment:
    part_index: int
    part_id: str
    filename: str | None
    declared_mime: str | None
    detected_mime: str | None
    disposition: str | None
    content_id: str | None
    size_bytes: int
    sha256: str
    data: bytes


@dataclass(frozen=True, slots=True)
class ParsedMime:
    text_plain: str | None
    text_html: str | None
    attachments: tuple[ParsedAttachment, ...] = ()
    warnings: tuple[ParseWarning, ...] = ()
    parser_version: str = ""
    metadata: dict[str, object] = field(default_factory=dict)
