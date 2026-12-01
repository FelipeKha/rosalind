"""Secret-store port.

Source credentials are persisted as references only; the secret value is read at
use time from a dedicated secret store and never written to the database or
logs.
"""

from __future__ import annotations

from typing import Protocol


class SecretStore(Protocol):
    def get(self, reference: str) -> str: ...

    def put(self, reference: str, value: str) -> None: ...

    def delete(self, reference: str) -> None: ...
