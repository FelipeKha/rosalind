"""Immutable release manifest: services, target revisions and dependencies.

The manifest declares which Alembic revision each service schema must reach for
a release and the dependency order between services. Ordering is always computed
from ``depends_on`` (a topological sort), never from YAML order, service names or
revision strings.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

SUPPORTED_MANIFEST_VERSIONS = frozenset({1})


class ManifestError(ValueError):
    """The release manifest is malformed or inconsistent."""


@dataclass(frozen=True, slots=True)
class ManifestComponent:
    name: str
    migration_environment: str
    target_revision: str
    depends_on: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Manifest:
    manifest_version: int
    release_id: str
    artifact: str
    components: Mapping[str, ManifestComponent]

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> Manifest:
        data = _as_mapping(data, "manifest")
        manifest_version = _require_int(data, "manifest_version")
        if manifest_version not in SUPPORTED_MANIFEST_VERSIONS:
            raise ManifestError(f"unsupported manifest_version {manifest_version}")

        raw_components = _as_mapping(data.get("components"), "components")
        if not raw_components:
            raise ManifestError("manifest must declare at least one component")

        components: dict[str, ManifestComponent] = {}
        for name, raw in raw_components.items():
            if not isinstance(name, str) or not name:
                raise ManifestError("component names must be non-empty strings")
            component = _parse_component(name, raw)
            components[name] = component

        for component in components.values():
            for dependency in component.depends_on:
                if dependency not in components:
                    raise ManifestError(
                        f"component {component.name!r} depends on unknown "
                        f"component {dependency!r}"
                    )
                if dependency == component.name:
                    raise ManifestError(
                        f"component {component.name!r} cannot depend on itself"
                    )

        manifest = cls(
            manifest_version=manifest_version,
            release_id=_require_str(data, "release_id"),
            artifact=_require_str(data, "artifact"),
            components=components,
        )
        # Fail early on dependency cycles.
        manifest.topological_order()
        return manifest

    def topological_order(self) -> tuple[str, ...]:
        """Return component names in dependency order (dependencies first)."""
        indegree = {name: 0 for name in self.components}
        dependents: dict[str, list[str]] = {name: [] for name in self.components}
        for name, component in self.components.items():
            for dependency in component.depends_on:
                dependents[dependency].append(name)
                indegree[name] += 1

        ready = deque(name for name in self.components if indegree[name] == 0)
        order: list[str] = []
        while ready:
            name = ready.popleft()
            order.append(name)
            for dependent in dependents[name]:
                indegree[dependent] -= 1
                if indegree[dependent] == 0:
                    ready.append(dependent)

        if len(order) != len(self.components):
            raise ManifestError("component dependencies contain a cycle")
        return tuple(order)


def order_components(
    components: Sequence[ManifestComponent],
) -> tuple[ManifestComponent, ...]:
    """Order a set of components so dependencies come first."""
    by_name = {component.name: component for component in components}
    if len(by_name) != len(components):
        raise ManifestError("duplicate component names")

    indegree = {name: 0 for name in by_name}
    dependents: dict[str, list[str]] = {name: [] for name in by_name}
    for component in components:
        for dependency in component.depends_on:
            if dependency not in by_name:
                raise ManifestError(
                    f"component {component.name!r} depends on unknown "
                    f"component {dependency!r}"
                )
            dependents[dependency].append(component.name)
            indegree[component.name] += 1

    ready = deque(name for name in by_name if indegree[name] == 0)
    order: list[str] = []
    while ready:
        name = ready.popleft()
        order.append(name)
        for dependent in dependents[name]:
            indegree[dependent] -= 1
            if indegree[dependent] == 0:
                ready.append(dependent)

    if len(order) != len(by_name):
        raise ManifestError("component dependencies contain a cycle")
    return tuple(by_name[name] for name in order)


def _parse_component(name: str, raw: object) -> ManifestComponent:
    data = _as_mapping(raw, f"component {name!r}")
    return ManifestComponent(
        name=name,
        migration_environment=_require_str(data, "migration_environment"),
        target_revision=_require_str(data, "target_revision"),
        depends_on=_str_tuple(data, "depends_on"),
    )


def _as_mapping(value: object, context: str) -> Mapping[str, object]:
    if not isinstance(value, Mapping):
        raise ManifestError(f"{context} must be an object")
    return {str(key): item for key, item in value.items()}


def _require_str(data: Mapping[str, object], key: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value:
        raise ManifestError(f"{key!r} must be a non-empty string")
    return value


def _require_int(data: Mapping[str, object], key: str) -> int:
    value = data.get(key)
    if isinstance(value, bool) or not isinstance(value, int):
        raise ManifestError(f"{key!r} must be an integer")
    return value


def _str_tuple(data: Mapping[str, object], key: str) -> tuple[str, ...]:
    value = data.get(key, [])
    if value is None:
        return ()
    if not isinstance(value, (list, tuple)):
        raise ManifestError(f"{key!r} must be a list of strings")
    items: list[str] = []
    for item in value:
        if not isinstance(item, str) or not item:
            raise ManifestError(f"{key!r} must be a list of non-empty strings")
        items.append(item)
    return tuple(items)
