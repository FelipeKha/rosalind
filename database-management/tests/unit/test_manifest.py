from __future__ import annotations

import pytest

from rosalind_database_management.domain.manifest import Manifest, ManifestError


def _manifest(components: dict[str, object]) -> dict[str, object]:
    return {
        "manifest_version": 1,
        "release_id": "1.0.0",
        "artifact": "registry.example/rosalind-migrator@sha256:abc",
        "components": components,
    }


def test_parse_and_topological_order() -> None:
    manifest = Manifest.from_dict(
        _manifest(
            {
                "indexing": {
                    "migration_environment": "indexing",
                    "target_revision": "0003",
                    "depends_on": ["content"],
                },
                "source": {
                    "migration_environment": "source",
                    "target_revision": "0001",
                    "depends_on": [],
                },
                "content": {
                    "migration_environment": "content",
                    "target_revision": "0002",
                    "depends_on": ["source"],
                },
            }
        )
    )
    assert manifest.release_id == "1.0.0"
    assert manifest.topological_order() == ("source", "content", "indexing")


def test_dependencies_come_before_dependents_regardless_of_yaml_order() -> None:
    manifest = Manifest.from_dict(
        _manifest(
            {
                "content": {
                    "migration_environment": "content",
                    "target_revision": "0002",
                    "depends_on": ["source"],
                },
                "source": {
                    "migration_environment": "source",
                    "target_revision": "0001",
                },
            }
        )
    )
    order = manifest.topological_order()
    assert order.index("source") < order.index("content")


def test_unknown_dependency_rejected() -> None:
    with pytest.raises(ManifestError):
        Manifest.from_dict(
            _manifest(
                {
                    "content": {
                        "migration_environment": "content",
                        "target_revision": "0001",
                        "depends_on": ["source"],
                    }
                }
            )
        )


def test_cycle_rejected() -> None:
    with pytest.raises(ManifestError):
        Manifest.from_dict(
            _manifest(
                {
                    "a": {
                        "migration_environment": "a",
                        "target_revision": "1",
                        "depends_on": ["b"],
                    },
                    "b": {
                        "migration_environment": "b",
                        "target_revision": "1",
                        "depends_on": ["a"],
                    },
                }
            )
        )


def test_unsupported_manifest_version_rejected() -> None:
    data = _manifest(
        {
            "source": {
                "migration_environment": "source",
                "target_revision": "0001",
            }
        }
    )
    data["manifest_version"] = 2
    with pytest.raises(ManifestError):
        Manifest.from_dict(data)


def test_bool_is_not_an_integer_version() -> None:
    data = _manifest(
        {
            "source": {
                "migration_environment": "source",
                "target_revision": "0001",
            }
        }
    )
    data["manifest_version"] = True
    with pytest.raises(ManifestError):
        Manifest.from_dict(data)


def test_empty_components_rejected() -> None:
    with pytest.raises(ManifestError):
        Manifest.from_dict(_manifest({}))
