from __future__ import annotations

import json
from pathlib import Path

import httpx

from rag_eval.corpus.match import MATCH_COLUMNS, write_mapping
from rag_eval.seeding.jmap import JmapClient, JmapSettings
from rag_eval.seeding.seed import seed_stalwart
from rag_eval.state import read_identifiers, write_identifiers

SESSION_URL = "https://stalwart.test/.well-known/jmap"
API_URL = "https://stalwart.test/api"
UPLOAD_URL = "https://stalwart.test/upload/{accountId}/"


def test_seed_is_resumable_and_uses_idempotency_keyword(tmp_path: Path) -> None:
    raw_root = tmp_path / "raw"
    source = raw_root / "maildir" / "alice" / "inbox" / "1."
    source.parent.mkdir(parents=True)
    raw_message = b"Subject: Original\r\n\r\nPreserved bytes.\r\n"
    source.write_bytes(raw_message)

    mapping = tmp_path / "mapping.csv"
    row = {column: "" for column in MATCH_COLUMNS}
    row.update(
        document_id="d_one",
        user="alice",
        source_path="alice/inbox/1.",
        raw_path="maildir/alice/inbox/1.",
        match_status="matched",
    )
    write_mapping(mapping, [row])
    state = tmp_path / "identifiers.csv"

    imported: dict[str, str] = {}
    uploads: list[bytes] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET" and str(request.url) == SESSION_URL:
            return httpx.Response(
                200,
                json={
                    "apiUrl": API_URL,
                    "uploadUrl": UPLOAD_URL,
                    "primaryAccounts": {"urn:ietf:params:jmap:mail": "account-1"},
                },
            )
        if request.url.path == "/upload/account-1/":
            uploads.append(request.content)
            assert request.headers["content-type"] == "message/rfc822"
            return httpx.Response(200, json={"blobId": "blob-1"})
        if str(request.url) == API_URL:
            calls = json.loads(request.content)["methodCalls"]
            method, arguments, call_id = calls[0]
            if method == "Mailbox/get":
                result = {"list": [{"id": "mailbox-1", "name": "enronqa-test"}]}
            elif method == "Email/query":
                keyword = arguments["filter"]["hasKeyword"]
                result = {"ids": [imported[keyword]] if keyword in imported else []}
            elif method == "Email/import":
                creation = arguments["emails"]["seed"]
                keyword = next(iter(creation["keywords"]))
                imported[keyword] = "email-1"
                result = {"imported": {"seed": {"id": "email-1"}}}
            else:
                raise AssertionError(method)
            return httpx.Response(
                200, json={"methodResponses": [[method, result, call_id]]}
            )
        raise AssertionError(f"unexpected request {request.method} {request.url}")

    client = JmapClient(
        JmapSettings(
            session_url=SESSION_URL,
            mailbox="enronqa-test",
            bearer_token="not-printed",
        ),
        transport=httpx.MockTransport(handler),
    )
    with client:
        preview = seed_stalwart(
            mapping, state, raw_root, client, source_user="alice", dry_run=True
        )
        assert preview.would_import == 1
        assert not state.exists()

        first = seed_stalwart(
            mapping, state, raw_root, client, source_user="alice", batch_size=1
        )
        assert first.imported == 1
        assert read_identifiers(state)["d_one"]["stalwart_email_id"] == "email-1"
        assert uploads == [raw_message]

        rows = read_identifiers(state)
        rows["d_one"]["stalwart_email_id"] = ""
        rows["d_one"]["seed_status"] = ""
        write_identifiers(state, rows)
        retry = seed_stalwart(mapping, state, raw_root, client, source_user="alice")
        assert retry.existing == 1
        assert retry.imported == 0
        assert read_identifiers(state)["d_one"]["stalwart_email_id"] == "email-1"
        assert uploads == [raw_message]
