from __future__ import annotations

import io

import docx
import pymupdf
from openpyxl import Workbook

from rosalind_content_processing.adapters.outbound.extraction.attachments import (
    extract_blob,
)
from rosalind_content_processing.domain.attachment import (
    AttachmentExtraction,
    AttachmentStatus,
)


def _extract(data: bytes, *, mime: str, filename: str) -> AttachmentExtraction:
    return extract_blob(
        data=data,
        filename=filename,
        declared_mime=mime,
        detected_mime=None,
        max_output_chars=100_000,
    )


def test_text_attachment() -> None:
    result = _extract(b"hello transcript", mime="text/plain", filename="notes.txt")
    assert result.status is AttachmentStatus.DONE
    assert result.text is not None
    assert "hello transcript" in result.text


def test_pdf_attachment() -> None:
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((72, 72), "PDF hello")
    data = document.tobytes()
    document.close()

    result = _extract(data, mime="application/pdf", filename="doc.pdf")
    assert result.status is AttachmentStatus.DONE
    assert result.text is not None
    assert "PDF hello" in result.text
    assert result.page_count == 1


def test_docx_attachment() -> None:
    document = docx.Document()
    document.add_paragraph("DOCX hello")
    buffer = io.BytesIO()
    document.save(buffer)

    result = _extract(
        buffer.getvalue(),
        mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        filename="doc.docx",
    )
    assert result.status is AttachmentStatus.DONE
    assert result.text is not None
    assert "DOCX hello" in result.text


def test_xlsx_attachment() -> None:
    workbook = Workbook()
    sheet = workbook.active
    assert sheet is not None
    sheet["A1"] = "XLSX hello"
    buffer = io.BytesIO()
    workbook.save(buffer)

    result = _extract(
        buffer.getvalue(),
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        filename="sheet.xlsx",
    )
    assert result.status is AttachmentStatus.DONE
    assert result.text is not None
    assert "XLSX hello" in result.text


def test_unsupported_attachment() -> None:
    result = _extract(
        b"\x00\x01\x02", mime="application/octet-stream", filename="x.bin"
    )
    assert result.status is AttachmentStatus.UNSUPPORTED
