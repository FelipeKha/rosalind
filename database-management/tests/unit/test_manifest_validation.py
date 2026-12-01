from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

import pytest

from rosalind_database_management.application.ports.migration_environment import (
    MigrationEnvironment,
)
from rosalind_database_management.application.services.manifest_validation import (
    validate_manifest,
)
from rosalind_database_management.domain.manifest import Manifest, ManifestError


class FakeCatalog:
    def __init__(self, environments: Mapping[str, MigrationEnvironment]) -> None:
        self._environments = dict(environments)

    def get(self, key: str) -> MigrationEnvironment:
        return self._environments[key]

    def all(self) -> Mapping[str, MigrationEnvironment]:
        return self._environments


class FakeRevisions:
    def __init__(self, known: set[tuple[str, str]]) -> None:
        self._known = known

    def has_revision(self, environment_key: str, revision: str) -> bool:
        return (environment_key, revision) in self._known


def _manifest() -> Manifest:
    return Manifest.from_dict(
        {
            "manifest_version": 1,
            "release_id": "1.0.0",
            "artifact": "img@sha256:abc",
            "components": {
                "source": {
                    "migration_environment": "source",
                    "target_revision": "0001",
                },
                "content": {
                    "migration_environment": "content",
                    "target_revision": "0002",
                    "depends_on": ["source"],
                },
            },
        }
    )


def test_valid_manifest_passes(tmp_path: Path) -> None:
    environments = {
        "source": MigrationEnvironment("source", tmp_path, "source"),
        "content": MigrationEnvironment("content", tmp_path, "content"),
    }
    validate_manifest(
        _manifest(),
        FakeCatalog(environments),
        FakeRevisions({("source", "0001"), ("content", "0002")}),
    )


def test_missing_environment_rejected(tmp_path: Path) -> None:
    environments = {"source": MigrationEnvironment("source", tmp_path, "source")}
    with pytest.raises(ManifestError):
        validate_manifest(
            _manifest(),
            FakeCatalog(environments),
            FakeRevisions({("source", "0001"), ("content", "0002")}),
        )


def test_unknown_target_revision_rejected(tmp_path: Path) -> None:
    environments = {
        "source": MigrationEnvironment("source", tmp_path, "source"),
        "content": MigrationEnvironment("content", tmp_path, "content"),
    }
    with pytest.raises(ManifestError):
        validate_manifest(
            _manifest(),
            FakeCatalog(environments),
            FakeRevisions({("source", "0001")}),
        )
