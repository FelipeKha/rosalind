"""Subprocess entry point for isolated attachment extraction.

Reads the blob from a temporary file (never via argv), extracts text, and prints
one JSON line. The parent enforces timeout and memory limits.
"""

from __future__ import annotations

import json
import sys

from rosalind_content_processing.adapters.outbound.extraction.attachments import (
    extract_blob,
)
from rosalind_content_processing.domain.attachment import AttachmentExtraction


def _optional(value: str) -> str | None:
    return None if value == "-" else value


def _to_dict(result: AttachmentExtraction) -> dict[str, object]:
    return {
        "status": result.status.value,
        "text": result.text,
        "method": result.method,
        "page_count": result.page_count,
        "error": result.error,
        "truncated": result.truncated,
    }


def main(argv: list[str]) -> int:
    path, filename, declared, detected, max_chars = argv[1:6]
    with open(path, "rb") as handle:
        data = handle.read()
    result = extract_blob(
        data=data,
        filename=_optional(filename),
        declared_mime=_optional(declared),
        detected_mime=_optional(detected),
        max_output_chars=int(max_chars),
    )
    print(json.dumps(_to_dict(result)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
