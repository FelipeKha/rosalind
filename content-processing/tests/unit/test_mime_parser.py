from __future__ import annotations

from email.message import EmailMessage

from rosalind_content_processing.adapters.outbound.extraction.mime import (
    StdlibMimeParser,
)


def test_plain_text_message() -> None:
    raw = (
        b"Subject: hi\r\nContent-Type: text/plain; charset=utf-8\r\n\r\nHello world\r\n"
    )
    parsed = StdlibMimeParser().parse(raw)
    assert parsed.text_plain is not None
    assert "Hello world" in parsed.text_plain
    assert parsed.text_html is None
    assert parsed.attachments == ()


def test_multipart_alternative_extracts_both() -> None:
    message = EmailMessage()
    message["Subject"] = "hi"
    message.set_content("plain body")
    message.add_alternative(
        "<html><body><p>html body</p></body></html>", subtype="html"
    )

    parsed = StdlibMimeParser().parse(message.as_bytes())
    assert parsed.text_plain is not None
    assert "plain body" in parsed.text_plain
    assert parsed.text_html is not None
    assert "html body" in parsed.text_html


def test_attachment_is_separated() -> None:
    message = EmailMessage()
    message["Subject"] = "hi"
    message.set_content("body")
    message.add_attachment(
        b"%PDF-1.7 fake",
        maintype="application",
        subtype="pdf",
        filename="doc.pdf",
    )

    parsed = StdlibMimeParser().parse(message.as_bytes())
    assert len(parsed.attachments) == 1
    attachment = parsed.attachments[0]
    assert attachment.filename == "doc.pdf"
    assert attachment.declared_mime == "application/pdf"
    assert attachment.detected_mime == "application/pdf"
    assert attachment.size_bytes == len(b"%PDF-1.7 fake")
