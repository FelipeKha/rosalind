"""Validate a release manifest against the available migration environments."""

from __future__ import annotations

from rosalind_database_management.application.ports.migration_environment import (
    EnvironmentCatalog,
    RevisionCatalog,
)
from rosalind_database_management.domain.manifest import Manifest, ManifestError


def validate_manifest(
    manifest: Manifest,
    catalog: EnvironmentCatalog,
    revisions: RevisionCatalog,
) -> None:
    """Ensure every component resolves to an environment and target revision.

    Structural validation (known dependencies, acyclic graph) already happened
    in :meth:`Manifest.from_dict`; this checks the artifact contents.
    """
    for name, component in manifest.components.items():
        try:
            environment = catalog.get(component.migration_environment)
        except KeyError as exc:
            raise ManifestError(
                f"component {name!r} references unknown migration environment "
                f"{component.migration_environment!r}"
            ) from exc

        if not environment.script_location.is_dir():
            raise ManifestError(
                f"component {name!r} migration environment is missing at "
                f"{environment.script_location}"
            )

        if not revisions.has_revision(
            component.migration_environment, component.target_revision
        ):
            raise ManifestError(
                f"component {name!r} target revision "
                f"{component.target_revision!r} is not in the migration graph"
            )
