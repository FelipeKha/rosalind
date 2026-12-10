from __future__ import annotations

from pathlib import Path

import pytest

from rosalind_identity.adapters.outbound.secrets import FileSecretProvider


def test_reads_secret_under_root(tmp_path: Path) -> None:
    (tmp_path / "env" / "abc").mkdir(parents=True)
    (tmp_path / "env" / "abc" / "indexing").write_text("s3cret", encoding="utf-8")
    provider = FileSecretProvider(tmp_path)
    assert provider.get_secret("env/abc/indexing") == "s3cret"


@pytest.mark.parametrize("reference", ["", "/abs", "../escape", "env/../../x"])
def test_rejects_escaping_references(tmp_path: Path, reference: str) -> None:
    provider = FileSecretProvider(tmp_path)
    with pytest.raises(ValueError):
        provider.get_secret(reference)
