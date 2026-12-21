from __future__ import annotations

import io
import json
from pathlib import Path

from rag_eval.events import EventLogger


def test_events_are_ordered_and_redacted(tmp_path: Path) -> None:
    path = tmp_path / "events.jsonl"
    console = io.StringIO()
    logger = EventLogger(path, run_id="run-1", plan_id="smoke", console=console)
    logger.register_secret("super-secret-token")
    logger.emit("seed", "started", message="seed with super-secret-token")
    logger.emit(
        "seed",
        "succeeded",
        message="seeded 1",
        details={"header": "Bearer abc.def.ghi"},
    )
    events = [json.loads(line) for line in path.read_text().splitlines()]
    assert [event["seq"] for event in events] == [1, 2]
    assert [event["outcome"] for event in events] == ["info", "info"]
    text = path.read_text() + console.getvalue()
    assert "super-secret-token" not in text
    assert "abc.def.ghi" not in text
    assert "[redacted]" in text


def test_quiet_suppresses_progress_not_failures(tmp_path: Path) -> None:
    console = io.StringIO()
    logger = EventLogger(
        tmp_path / "events.jsonl",
        run_id="run-1",
        quiet=True,
        console=console,
    )
    logger.emit("ingestion", "progress", outcome="progress", message="waiting")
    logger.emit(
        "ingestion",
        "failed",
        outcome="failed",
        level="error",
        message="failed",
    )
    output = console.getvalue()
    assert "waiting" not in output
    assert "failed" in output
