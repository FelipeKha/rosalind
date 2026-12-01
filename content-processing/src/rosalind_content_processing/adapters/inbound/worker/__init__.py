"""Content processing worker bootstrap.

Workflows and activities are added in the orchestration milestone. Until then
the entry point exits with a clear message rather than silently idling.
"""

from __future__ import annotations

from rosalind_content_processing.config import settings
from rosalind_content_processing.logging import configure_logging


def main() -> None:
    configure_logging(settings.log_level, settings.log_format)
    raise SystemExit(
        "content-processing worker has no registered workflows yet "
        "(orchestration milestone)"
    )


if __name__ == "__main__":
    main()
