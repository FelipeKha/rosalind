from __future__ import annotations

from rosalind_content_processing.domain.html import HtmlDocument
from rosalind_content_processing.domain.text import select_clean_text


def _doc(text: str, *, quote: bool = False) -> HtmlDocument:
    return HtmlDocument(text=text, blocks=(), has_quote_structure=quote)


def test_prefers_usable_plain_text() -> None:
    text, method = select_clean_text("plain body", _doc("html body"))
    assert method == "plain"
    assert text == "plain body"


def test_falls_back_to_html_when_plain_is_missing() -> None:
    text, method = select_clean_text(None, _doc("html body"))
    assert method == "html"
    assert text == "html body"


def test_stub_plain_prefers_html() -> None:
    text, method = select_clean_text("https://example.test/view", _doc("real body"))
    assert method == "html"
    assert text == "real body"


def test_quote_structure_prefers_html() -> None:
    text, method = select_clean_text("plain body", _doc("structured", quote=True))
    assert method == "html"
    assert text == "structured"
