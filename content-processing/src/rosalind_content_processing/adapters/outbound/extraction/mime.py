"""Standard-library MIME parser adapter.

Provider-neutral: parses one RFC 5322 message into plain/html body alternatives
and attachment parts. Treats every failure as a diagnostic rather than raising;
no remote resources are fetched.
"""

from __future__ import annotations

import hashlib
from email import policy
from email.parser import BytesParser

from rosalind_content_processing.domain.mime import (
    ParsedAttachment,
    ParsedMime,
    ParseWarning,
)

PARSER_VERSION = "stdlib-email/1"

_parser = BytesParser(policy=policy.default)

_MAX_DEPTH = 16


class StdlibMimeParser:
    version = PARSER_VERSION

    def parse(self, raw: bytes) -> ParsedMime:
        warnings: list[ParseWarning] = []
        try:
            message = _parser.parsebytes(raw)
        except Exception as exc:  # noqa: BLE001 - malformed input is data
            return ParsedMime(
                text_plain=None,
                text_html=None,
                warnings=(ParseWarning("mime_parse_failed", str(exc)),),
                parser_version=self.version,
            )

        text_plain: str | None = None
        text_html: str | None = None
        attachments: list[ParsedAttachment] = []
        part_index = 0

        def visit(part, depth: int) -> None:  # type: ignore[no-untyped-def]
            nonlocal text_plain, text_html, part_index
            content_type = part.get_content_type()
            if part.get_content_maintype() == "multipart":
                if depth >= _MAX_DEPTH:
                    warnings.append(
                        ParseWarning("max_nesting", "MIME nesting limit reached")
                    )
                    return
                for sub in part.iter_parts():
                    visit(sub, depth + 1)
                return
            if content_type == "text/plain" and _is_body_part(part):
                if text_plain is None:
                    text_plain = _decode_text(part, warnings)
                return
            if content_type == "text/html" and _is_body_part(part):
                if text_html is None:
                    text_html = _decode_text(part, warnings)
                return
            if _is_attachment(part):
                attachments.append(_build_attachment(part, part_index, warnings))
                part_index += 1

        visit(message, 0)
        return ParsedMime(
            text_plain=text_plain,
            text_html=text_html,
            attachments=tuple(attachments),
            warnings=tuple(warnings),
            parser_version=self.version,
        )


def _is_body_part(part) -> bool:  # type: ignore[no-untyped-def]
    return (
        part.get_content_disposition() != "attachment" and part.get_filename() is None
    )


def _is_attachment(part) -> bool:  # type: ignore[no-untyped-def]
    if (
        part.get_content_disposition() == "attachment"
        or part.get_filename() is not None
    ):
        return True
    return part.get_content_type() not in ("text/plain", "text/html")


def _decode_text(part, warnings: list[ParseWarning]) -> str:  # type: ignore[no-untyped-def]
    try:
        content = part.get_content()
    except LookupError, UnicodeDecodeError, ValueError:
        warnings.append(
            ParseWarning(
                "undecodable_text", f"could not decode {part.get_content_type()}"
            )
        )
        payload = part.get_payload(decode=True)
        return payload.decode("utf-8", errors="replace") if payload else ""
    if isinstance(content, bytes):
        warnings.append(
            ParseWarning(
                "undecodable_text", f"could not decode {part.get_content_type()}"
            )
        )
        return content.decode("utf-8", errors="replace")
    return content


def _build_attachment(  # type: ignore[no-untyped-def]
    part, part_index: int, warnings: list[ParseWarning]
) -> ParsedAttachment:
    content_type = part.get_content_type()
    filename = part.get_filename()
    disposition = part.get_content_disposition()
    if disposition is None:
        disposition = "attachment" if filename else "inline"

    if content_type == "message/rfc822":
        embedded = part.get_content()
        data = (
            embedded.as_bytes()
            if hasattr(embedded, "as_bytes")
            else (part.get_payload(decode=True) or b"")
        )
    else:
        data = part.get_payload(decode=True) or b""

    detected = _detect_mime(data)
    content_id = part.get("Content-ID")

    return ParsedAttachment(
        part_index=part_index,
        part_id=f"part-{part_index}",
        filename=filename,
        declared_mime=content_type,
        detected_mime=detected,
        disposition=disposition,
        content_id=str(content_id).strip() if content_id else None,
        size_bytes=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
        data=data,
    )


def _detect_mime(data: bytes) -> str | None:
    if data.startswith(b"%PDF-"):
        return "application/pdf"
    if data.startswith(b"PK\x03\x04"):
        return "application/zip"
    head = data[:512].lstrip().lower()
    if head.startswith(b"<!doctype html") or b"<html" in head:
        return "text/html"
    return None
