from __future__ import annotations

import hashlib
from email import policy
from email.parser import BytesParser
from pathlib import Path

from rag_eval.io import write_json, write_jsonl
from rag_eval.messages import (
    CONVERTER_VERSION,
    MESSAGE_SOURCE,
    convert_document,
    materialize_messages,
)


def _dataset(tmp_path: Path) -> Path:
    dataset = tmp_path / "dataset"
    dataset.mkdir()
    document = {
        "content_sha256": "source-hash",
        "document_id": "d_one",
        "email": (
            "Subject: FW: Ameren\n"
            "Sender: stephanie.panus@enron.com\n"
            "Recipients: ['m..presto@enron.com', 'David']\n"
            "File: phanis-s/sent_items/4.\n"
            "====================\n"
            "Will you forward this message regarding Ameren?"
        ),
        "mailbox": "phanis-s",
        "source_path": "phanis-s/sent_items/4.",
    }
    write_jsonl(dataset / "documents.jsonl", [document])
    write_json(dataset / "manifest.json", {"files": {}})
    return dataset


def test_reconstruction_is_deterministic_valid_and_preserves_evidence() -> None:
    document = {
        "content_sha256": "source-hash",
        "document_id": "d_one",
        "email": (
            "Subject: Hello\r\nBcc: injected@example.test\n"
            "Sender: alice@example.test\n"
            "====================\nFull evidence body."
        ),
        "mailbox": "alice",
        "source_path": "alice/inbox/1.",
    }
    first = convert_document(document)
    second = convert_document(document)
    assert first == second
    message = BytesParser(policy=policy.default).parsebytes(first)
    assert message["Subject"] == "Hello"
    assert message["Bcc"] is None
    assert message["Date"] is None
    assert message["X-Rosalind-Eval-Origin"] == MESSAGE_SOURCE
    assert message["X-Rosalind-Eval-Converter"] == CONVERTER_VERSION
    assert message["Message-ID"].startswith("<enronqa-d_one-")
    body = message.get_body(preferencelist=("plain",)).get_content()
    assert "Full evidence body." in body
    assert "Bcc: injected" in body  # preserved as evidence, not interpreted as a header


def test_materialization_reuses_and_recovers_corrupt_cache(tmp_path: Path) -> None:
    dataset = _dataset(tmp_path)
    cache = tmp_path / "messages"

    created = materialize_messages(dataset, cache, document_ids={"d_one"})
    assert created.created == 1
    assert created.failed == 0
    message = created.messages[0]
    digest = hashlib.sha256(message.path.read_bytes()).hexdigest()
    assert digest == message.generated_sha256

    reused = materialize_messages(dataset, cache, document_ids={"d_one"})
    assert reused.reused == 1
    assert reused.created == 0

    message.path.write_bytes(b"corrupt")
    recovered = materialize_messages(dataset, cache, document_ids={"d_one"})
    assert recovered.regenerated == 1
    assert hashlib.sha256(message.path.read_bytes()).hexdigest() == digest

    forced = materialize_messages(dataset, cache, document_ids={"d_one"}, force=True)
    assert forced.regenerated == 1
    assert hashlib.sha256(message.path.read_bytes()).hexdigest() == digest


def test_missing_selected_document_is_reported(tmp_path: Path) -> None:
    dataset = _dataset(tmp_path)
    result = materialize_messages(
        dataset, tmp_path / "messages", document_ids={"not-found"}
    )
    assert result.failed == 1
    assert result.failures[0].document_id == "not-found"
