from __future__ import annotations

from pathlib import Path

import pytest

from rosalind_control_plane.adapters.outbound.file_secrets import FileSecretStore


def test_put_get_delete_round_trip(tmp_path: Path) -> None:
    store = FileSecretStore(tmp_path)
    store.put("mail/env/db", "s3cr3t")
    assert store.get("mail/env/db") == "s3cr3t"
    assert (tmp_path / "mail/env/db").stat().st_mode & 0o777 == 0o600

    store.delete("mail/env/db")
    with pytest.raises(KeyError):
        store.get("mail/env/db")


def test_missing_reference_raises_key_error(tmp_path: Path) -> None:
    store = FileSecretStore(tmp_path)
    with pytest.raises(KeyError):
        store.get("mail/missing/db")


def test_put_replaces_existing_value(tmp_path: Path) -> None:
    store = FileSecretStore(tmp_path)
    store.put("mail/env/db", "first")
    store.put("mail/env/db", "second")
    assert store.get("mail/env/db") == "second"


@pytest.mark.parametrize(
    "reference",
    ["", "/absolute/path", "../escape", "mail/../../escape", "mail/./db"],
)
def test_invalid_references_are_rejected(tmp_path: Path, reference: str) -> None:
    store = FileSecretStore(tmp_path)
    with pytest.raises(ValueError):
        store.put(reference, "value")
