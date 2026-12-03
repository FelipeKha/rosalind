"""Filesystem-backed secret store for single-host deployments.

References are relative POSIX paths under a configured root (for example
``mail/<environment_id>/db``). Values are written with ``0600`` permissions.
This is an MVP store; a dedicated secrets manager can satisfy the same port.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

__all__ = ["FileSecretStore"]


class FileSecretStore:
    def __init__(self, root: Path) -> None:
        self._root = root.resolve()

    def put(self, reference: str, value: str) -> None:
        path = self._path(reference)
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        handle, temporary = tempfile.mkstemp(dir=path.parent)
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                stream.write(value)
            os.chmod(temporary, 0o600)
            os.replace(temporary, path)
        except BaseException:
            Path(temporary).unlink(missing_ok=True)
            raise

    def get(self, reference: str) -> str:
        path = self._path(reference)
        try:
            return path.read_text(encoding="utf-8")
        except FileNotFoundError as exc:
            raise KeyError(reference) from exc

    def delete(self, reference: str) -> None:
        self._path(reference).unlink(missing_ok=True)

    def _path(self, reference: str) -> Path:
        if not reference or reference.startswith("/"):
            raise ValueError(f"invalid secret reference {reference!r}")
        parts = reference.split("/")
        if any(part in ("", ".", "..") for part in parts):
            raise ValueError(f"invalid secret reference {reference!r}")
        path = self._root.joinpath(*parts)
        resolved = path.resolve()
        if resolved != self._root and self._root not in resolved.parents:
            raise ValueError(f"secret reference escapes root: {reference!r}")
        return resolved
