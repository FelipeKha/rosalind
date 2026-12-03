"""Port for server-side secret storage.

The control plane never stores credential values in its database or returns
them in API responses. It stores opaque references and resolves values only in
trusted server-side code (the provisioner).
"""

from __future__ import annotations

from typing import Protocol

__all__ = ["SecretStore"]


class SecretStore(Protocol):
    def put(self, reference: str, value: str) -> None:
        """Store (or replace) the value for a reference."""

    def get(self, reference: str) -> str:
        """Return the value for a reference or raise ``KeyError``."""

    def delete(self, reference: str) -> None:
        """Remove a reference if present."""
