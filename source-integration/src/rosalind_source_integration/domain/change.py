"""A normalised page of source changes."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SourceChangePage:
    """Created/updated/destroyed source object ids between two state tokens.

    ``has_more_changes`` means the source has more changes after ``new_state``;
    the caller must keep draining from ``new_state``.
    """

    object_type: str
    created: tuple[str, ...]
    updated: tuple[str, ...]
    destroyed: tuple[str, ...]
    old_state: str
    new_state: str
    has_more_changes: bool
