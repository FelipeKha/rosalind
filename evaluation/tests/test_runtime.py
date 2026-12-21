from __future__ import annotations

from pathlib import Path

import pytest

from rag_eval.events import EventLogger
from rag_eval.runtime import (
    RuntimeSettings,
    RuntimeUnavailable,
    ensure_shared_services,
)


def test_managed_mode_never_launches(tmp_path: Path) -> None:
    logger = EventLogger(tmp_path / "events.jsonl", run_id="run")
    called = False

    def probe() -> bool:
        raise RuntimeError("down")

    with pytest.raises(RuntimeUnavailable, match="managed mode"):
        ensure_shared_services(
            RuntimeSettings(mode="managed"),
            [("service", probe)],
            logger=logger,
        )
    assert not called


def test_local_mode_invokes_existing_recipe_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake_just = bin_dir / "just"
    fake_just.write_text('#!/bin/sh\ntouch "$PWD/started"\n')
    fake_just.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}:{Path('/usr/bin')}:{Path('/bin')}")

    logger = EventLogger(tmp_path / "events.jsonl", run_id="run")

    def probe() -> object:
        if not (repo / "started").exists():
            raise RuntimeError("not ready")
        return True

    ensure_shared_services(
        RuntimeSettings(
            mode="local",
            repo_root=repo,
            timeout_seconds=1,
            poll_seconds=0,
        ),
        [("service", probe)],
        logger=logger,
        sleep=lambda _: None,
    )
    assert (repo / "started").exists()
