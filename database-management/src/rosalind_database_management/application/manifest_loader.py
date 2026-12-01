"""Load a release manifest from an immutable YAML/JSON document."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

import yaml

from rosalind_database_management.domain.manifest import Manifest, ManifestError


def load_manifest_file(path: Path) -> Manifest:
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ManifestError(f"cannot read manifest {path}: {exc}") from exc
    except yaml.YAMLError as exc:
        raise ManifestError(f"manifest {path} is not valid YAML: {exc}") from exc
    if not isinstance(raw, Mapping):
        raise ManifestError(f"manifest {path} must be a mapping")
    return Manifest.from_dict(raw)
