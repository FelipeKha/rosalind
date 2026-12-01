from __future__ import annotations

import pytest

from rosalind_database_management.domain.manifest import (
    ManifestComponent,
    ManifestError,
    order_components,
)


def _component(name: str, depends_on: tuple[str, ...] = ()) -> ManifestComponent:
    return ManifestComponent(
        name=name,
        migration_environment=name,
        target_revision="0001",
        depends_on=depends_on,
    )


def test_dependencies_come_first() -> None:
    ordered = order_components(
        [_component("content", ("source",)), _component("source")]
    )
    assert [item.name for item in ordered] == ["source", "content"]


def test_cycle_rejected() -> None:
    with pytest.raises(ManifestError):
        order_components([_component("a", ("b",)), _component("b", ("a",))])


def test_unknown_dependency_rejected() -> None:
    with pytest.raises(ManifestError):
        order_components([_component("content", ("source",))])
