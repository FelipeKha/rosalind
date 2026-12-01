"""Object storage adapters."""

from __future__ import annotations

from rosalind_source_integration.adapters.outbound.object_storage.s3 import (
    S3ObjectStorage,
)

__all__ = ["S3ObjectStorage"]
