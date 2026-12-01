"""Attachment text extractors.

``extract_blob`` is a pure function over one blob's bytes and metadata. It never
raises for malformed input; every failure maps to an ``AttachmentStatus``. It
performs no I/O beyond in-memory library parsing and never fetches resources.
"""

from __future__ import annotations

import io

from rosalind_content_processing.adapters.outbound.extraction.html import (
    SelectolaxHtmlParser,
)
from rosalind_content_processing.domain.attachment import (
    AttachmentExtraction,
    AttachmentStatus,
)
from rosalind_content_processing.domain.text import clean_plain

_PDF_MIME = "application/pdf"
_DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
_XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

_TEXT_MIMES = {"text/plain", "text/csv", "text/markdown", "text/xml"}
_LEGACY_EXTENSIONS = {".doc", ".xls", ".ppt"}

_EXTENSION_MAP = {
    ".pdf": "pdf",
    ".docx": "docx",
    ".xlsx": "xlsx",
    ".txt": "text",
    ".csv": "text",
    ".md": "text",
    ".html": "html",
    ".htm": "html",
}


class _Encrypted(Exception):
    pass


class _Empty(Exception):
    pass


def _pick_key(
    detected_mime: str | None, declared_mime: str | None, filename: str | None
) -> str | None:
    for mime in (detected_mime, declared_mime):
        if not mime:
            continue
        normalized = mime.split(";", 1)[0].strip().lower()
        if normalized == _PDF_MIME:
            return "pdf"
        if normalized == _DOCX_MIME:
            return "docx"
        if normalized == _XLSX_MIME:
            return "xlsx"
        if normalized == "text/html":
            return "html"
        if normalized in _TEXT_MIMES or normalized.startswith("text/"):
            return "text"
    if filename and "." in filename:
        ext = "." + filename.rsplit(".", 1)[-1].lower()
        if ext in _LEGACY_EXTENSIONS:
            return "unsupported"
        if ext in _EXTENSION_MAP:
            return _EXTENSION_MAP[ext]
    return None


def extract_blob(
    *,
    data: bytes,
    filename: str | None,
    declared_mime: str | None,
    detected_mime: str | None,
    max_output_chars: int,
) -> AttachmentExtraction:
    key = _pick_key(detected_mime, declared_mime, filename)
    if key is None:
        return AttachmentExtraction(
            status=AttachmentStatus.UNSUPPORTED, error="no extractable type"
        )
    if key == "unsupported":
        return AttachmentExtraction(
            status=AttachmentStatus.UNSUPPORTED, error="legacy Office format"
        )

    extractor = {
        "pdf": _extract_pdf,
        "docx": _extract_docx,
        "xlsx": _extract_xlsx,
        "html": _extract_html,
        "text": _extract_text,
    }[key]

    try:
        text, page_count = extractor(data)
    except _Encrypted as exc:
        return AttachmentExtraction(
            status=AttachmentStatus.ENCRYPTED, method=key, error=str(exc)
        )
    except _Empty as exc:
        return AttachmentExtraction(
            status=AttachmentStatus.NEEDS_OCR, method=key, error=str(exc)
        )
    except Exception as exc:  # noqa: BLE001 - untrusted input, never raise
        return AttachmentExtraction(
            status=AttachmentStatus.FAILED,
            method=key,
            error=f"{type(exc).__name__}: {exc}",
        )

    text = clean_plain(text)
    truncated = False
    if len(text) > max_output_chars:
        text, truncated = _truncate(text, max_output_chars)

    if not text.strip():
        return AttachmentExtraction(
            status=AttachmentStatus.EMPTY,
            method=key,
            page_count=page_count,
            truncated=truncated,
        )
    return AttachmentExtraction(
        status=AttachmentStatus.DONE,
        text=text,
        method=key,
        page_count=page_count,
        truncated=truncated,
    )


def _truncate(text: str, cap: int) -> tuple[str, bool]:
    if len(text) <= cap:
        return text, False
    cut = text.rfind("\n", 0, cap)
    if cut <= 0:
        cut = cap
    return text[:cut], True


def _extract_text(data: bytes) -> tuple[str, int | None]:
    return data.decode("utf-8", errors="replace"), None


def _extract_html(data: bytes) -> tuple[str, int | None]:
    parsed = SelectolaxHtmlParser().parse(data.decode("utf-8", errors="replace"))
    return parsed.text, None


def _extract_pdf(data: bytes) -> tuple[str, int | None]:
    import pymupdf

    try:
        document = pymupdf.open(stream=data, filetype="pdf")
    except Exception as exc:  # noqa: BLE001 - corrupt PDF
        raise _Empty("PDF could not be opened") from exc
    try:
        if document.needs_pass or document.is_encrypted:
            raise _Encrypted("PDF is encrypted")
        page_count = document.page_count
        parts = [document.load_page(index).get_text() for index in range(page_count)]
    finally:
        document.close()
    text = "\n".join(parts)
    if not text.strip():
        raise _Empty("PDF has no text layer")
    return text, page_count


def _extract_docx(data: bytes) -> tuple[str, int | None]:
    import docx

    document = docx.Document(io.BytesIO(data))
    parts = [paragraph.text for paragraph in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            parts.append("\t".join(cell.text for cell in row.cells))
    return "\n".join(parts), None


def _extract_xlsx(data: bytes) -> tuple[str, int | None]:
    from openpyxl import load_workbook

    workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    parts: list[str] = []
    row_cap = 10_000
    cell_cap = 200
    try:
        for sheet in workbook.worksheets:
            parts.append(sheet.title)
            for index, row in enumerate(sheet.iter_rows(values_only=True)):
                if index >= row_cap:
                    break
                cells = [
                    "" if value is None else str(value) for value in row[:cell_cap]
                ]
                parts.append("\t".join(cells))
    finally:
        workbook.close()
    return "\n".join(parts), None


class InProcessAttachmentExtractor:
    """Direct extractor for trusted contexts and tests."""

    def __init__(self, *, max_output_chars: int) -> None:
        self._max_output_chars = max_output_chars

    def extract(
        self,
        *,
        data: bytes,
        filename: str | None,
        declared_mime: str | None,
        detected_mime: str | None,
    ) -> AttachmentExtraction:
        return extract_blob(
            data=data,
            filename=filename,
            declared_mime=declared_mime,
            detected_mime=detected_mime,
            max_output_chars=self._max_output_chars,
        )
