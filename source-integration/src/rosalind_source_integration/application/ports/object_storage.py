"""Object storage port for opaque raw message bytes."""

from __future__ import annotations

from collections.abc import Sequence
from typing import BinaryIO, Protocol


class ObjectStorage(Protocol):
    def put(self, key: str, data: bytes) -> None: ...

    def get(self, key: str) -> bytes: ...

    def download(self, key: str, dest: BinaryIO) -> None: ...

    def exists(self, key: str) -> bool: ...

    def delete_objects(self, keys: Sequence[str]) -> None: ...
