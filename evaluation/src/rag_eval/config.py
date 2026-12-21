"""TOML configuration helpers. Secrets are always resolved from the environment."""

from __future__ import annotations

import os
import tomllib
from pathlib import Path
from typing import Any


def load_toml(path: Path) -> dict[str, Any]:
    with path.open("rb") as handle:
        return tomllib.load(handle)


def secret(
    section: dict[str, Any], key: str, fallback: str | None = None
) -> str | None:
    env_name = section.get(key)
    if isinstance(env_name, str) and env_name:
        value = os.environ.get(env_name)
        if value is None:
            raise ValueError(f"environment variable {env_name} is not set")
        return value
    return fallback
