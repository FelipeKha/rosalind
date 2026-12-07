from __future__ import annotations

from rosalind_jmap_gateway.rewrite import (
    rebase_url,
    response_headers,
    rewrite_session,
    strip_request_headers,
)


def test_strip_request_headers_drops_untrusted_values() -> None:
    headers = {
        "Authorization": "Bearer token",
        "Content-Type": "application/json",
        "Host": "evil.example",
        "Cookie": "session=secret",
        "Forwarded": "for=1.2.3.4",
        "X-Forwarded-For": "1.2.3.4",
        "X-Real-IP": "1.2.3.4",
        "X-Tenant": "other-user",
        "X-Environment": "other-env",
        "X-Rosalind-Account": "someone-else",
        "Connection": "keep-alive",
    }

    stripped = strip_request_headers(headers)

    assert stripped == {
        "Authorization": "Bearer token",
        "Content-Type": "application/json",
    }


def test_rebase_url_replaces_only_origin() -> None:
    assert (
        rebase_url(
            "http://private:8080/jmap/download/{accountId}/{blobId}/{name}",
            "https://gateway.example",
        )
        == "https://gateway.example/jmap/download/{accountId}/{blobId}/{name}"
    )
    assert rebase_url("/jmap/relative", "https://gateway.example") == "/jmap/relative"


def test_rewrite_session_rewrites_all_urls() -> None:
    session = {
        "capabilities": {},
        "apiUrl": "http://private:8080/jmap/",
        "downloadUrl": "http://private:8080/jmap/download/{a}/{b}/{c}",
        "uploadUrl": "http://private:8080/jmap/upload/{a}/",
        "eventSourceUrl": "http://private:8080/jmap/event/",
    }

    rewritten = rewrite_session(session, "https://gateway.example")

    assert rewritten["apiUrl"] == "https://gateway.example/jmap/"
    assert rewritten["downloadUrl"].startswith("https://gateway.example/")
    assert rewritten["uploadUrl"].startswith("https://gateway.example/")
    assert rewritten["eventSourceUrl"].startswith("https://gateway.example/")
    assert rewritten["capabilities"] == {}


def test_response_headers_drop_hop_by_hop_and_cookies() -> None:
    headers = {
        "Content-Type": "application/json",
        "Content-Length": "10",
        "Content-Encoding": "gzip",
        "Set-Cookie": "secret=1",
        "Transfer-Encoding": "chunked",
        "Cache-Control": "no-store",
    }

    filtered = response_headers(headers)

    assert filtered == {
        "Content-Type": "application/json",
        "Cache-Control": "no-store",
    }
