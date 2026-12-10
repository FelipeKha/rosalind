"""Filesystem-backed ``SecretProvider`` for single-host deployments.

References are relative POSIX paths under a configured root, matching the
control-plane secret store layout. A dedicated secrets manager can satisfy the
same port without changing callers.
"""

from __future__ import annotations

from pathlib import Path

__all__ = ["FileSecretProvider"]


class FileSecretProvider:
    def __init__(self, root: Path) -> None:
        self._root = root.resolve()

    def get_secret(self, reference: str) -> str:
        return self._path(reference).read_text(encoding="utf-8")

    def _path(self, reference: str) -> Path:
        if not reference or reference.startswith("/"):
            raise ValueError(f"invalid secret reference {reference!r}")
        parts = reference.split("/")
        if any(part in ("", ".", "..") for part in parts):
            raise ValueError(f"invalid secret reference {reference!r}")
        resolved = self._root.joinpath(*parts).resolve()
        if resolved != self._root and self._root not in resolved.parents:
            raise ValueError(f"secret reference escapes root: {reference!r}")
        return resolved
