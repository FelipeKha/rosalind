"""Workflow/activity payload contracts.

Workflow arguments carry only identifiers, generations, tokens, and object
references. Never message content, credentials, or embeddings.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class PingInput:
    message: str


@dataclass(frozen=True)
class PingResult:
    message: str
