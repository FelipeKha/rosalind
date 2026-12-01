"""Object storage adapters."""

from __future__ import annotations

from rosalind_content_processing.adapters.outbound.object_storage.s3 import (
    S3RawMessageReader,
)

__all__ = ["S3RawMessageReader"]
