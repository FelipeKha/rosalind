"""Read raw ``.eml`` snapshots from object storage."""

from __future__ import annotations

from typing import Protocol


class RawMessageReader(Protocol):
    def get(self, key: str) -> bytes: ...
