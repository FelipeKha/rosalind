from __future__ import annotations

from pathlib import Path

from rag_eval.messages import MaterializedMessage
from rag_eval.seeding.seed import seed_materialized
from rag_eval.state import read_identifiers


class FakeJmap:
    def __init__(self) -> None:
        self.imports = 0

    def mailbox_id(self) -> str:
        return "inbox"

    def find_by_keyword(self, mailbox_id: str, keyword: str) -> str | None:
        return None

    def import_message(self, mailbox_id: str, keyword: str, raw_message: bytes) -> str:
        self.imports += 1
        return "stored-1"


def _message(tmp_path: Path, generated_hash: str) -> MaterializedMessage:
    path = tmp_path / "message.eml"
    path.write_bytes(b"Message-ID: <one@example.test>\r\n\r\nBody\r\n")
    return MaterializedMessage(
        document_id="d1",
        mailbox="alice",
        source_path="alice/inbox/1.",
        source_sha256="source-hash",
        generated_sha256=generated_hash,
        converter_version="reconstructed-enronqa-v1",
        path=path,
    )


def test_materialized_seed_reuses_and_rejects_changed_bytes(tmp_path: Path) -> None:
    state = tmp_path / "identifiers.csv"
    client = FakeJmap()
    first = seed_materialized([_message(tmp_path, "hash-a")], state, client)  # type: ignore[arg-type]
    assert first.imported == 1
    assert read_identifiers(state)["d1"]["generated_sha256"] == "hash-a"

    second = seed_materialized([_message(tmp_path, "hash-a")], state, client)  # type: ignore[arg-type]
    assert second.skipped == 1
    assert client.imports == 1

    changed = seed_materialized([_message(tmp_path, "hash-b")], state, client)  # type: ignore[arg-type]
    assert changed.failed == 1
    assert client.imports == 1
    row = read_identifiers(state)["d1"]
    assert row["seed_status"] == "failed"
    assert "corpus mismatch" in row["seed_error"]
