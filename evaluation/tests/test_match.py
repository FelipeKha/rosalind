from __future__ import annotations

from pathlib import Path

from rag_eval.corpus.match import match_sources, read_mapping
from rag_eval.io import write_jsonl


def _document(
    document_id: str, path: str, email: str, user: str = "alice"
) -> dict[str, str]:
    return {
        "content_sha256": document_id,
        "document_id": document_id,
        "email": email,
        "mailbox": user,
        "source_path": path,
    }


def test_matches_original_by_path_and_content(tmp_path: Path) -> None:
    dataset = tmp_path / "dataset"
    raw_root = tmp_path / "raw"
    original = raw_root / "maildir" / "alice" / "inbox" / "1."
    original.parent.mkdir(parents=True)
    original.write_bytes(
        b"Subject: Quarterly trade review\n"
        b"From: bob@example.test\n"
        b"To: alice@example.test\n"
        b"Content-Type: text/plain\n\n"
        b"The quarterly trade review mentions Columbia Energy Services.\n"
    )
    write_jsonl(
        dataset / "documents.jsonl",
        [
            _document(
                "d_one",
                "alice/inbox/1.",
                "Subject: Quarterly trade review\n"
                "The quarterly trade review mentions Columbia Energy Services.",
            ),
            _document("d_missing", "alice/inbox/2.", "Not present anywhere."),
        ],
    )
    result = match_sources(dataset, raw_root)
    assert result.matched == 1
    assert result.unmatched == 1
    rows = {row["document_id"]: row for row in read_mapping(result.mapping_path)}
    assert rows["d_one"]["match_status"] == "matched"
    assert rows["d_one"]["raw_path"] == "maildir/alice/inbox/1."
    assert rows["d_missing"]["match_status"] == "unmatched"


def test_marks_equal_candidates_ambiguous(tmp_path: Path) -> None:
    dataset = tmp_path / "dataset"
    raw_root = tmp_path / "raw"
    message = (
        b"Subject: Shared message\n\n"
        b"The shared content has enough words for comparison."
    )
    for root in ("first", "second"):
        path = raw_root / root / "alice" / "inbox" / "1."
        path.parent.mkdir(parents=True)
        path.write_bytes(message)
    write_jsonl(
        dataset / "documents.jsonl",
        [
            _document(
                "d_one",
                "alice/inbox/1.",
                "Subject: Shared message\n"
                "The shared content has enough words for comparison.",
            )
        ],
    )
    result = match_sources(dataset, raw_root)
    assert result.ambiguous == 1
    row = read_mapping(result.mapping_path)[0]
    assert row["match_status"] == "ambiguous"
    assert row["raw_path"] == ""
