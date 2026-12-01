"""Source capability and paging value objects."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SourceCapabilities:
    """Resolved capabilities for one authenticated source session."""

    username: str | None
    account_id: str
    api_url: str
    download_url: str
    event_source_url: str | None
    capabilities: frozenset[str]
    max_size_request: int | None = None
    max_objects_in_get: int | None = None


@dataclass(frozen=True)
class EmailPage:
    """One page of source email identifiers from a query."""

    source_ids: tuple[str, ...]
    position: int
    total: int | None
    query_state: str | None
