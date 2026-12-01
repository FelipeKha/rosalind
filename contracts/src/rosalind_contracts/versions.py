"""Version constants for the shared contracts.

Bump ``EVENT_SCHEMA_VERSION`` only for a breaking wire change; additive fields
keep the same version. Consumers reject unknown ``(event_type, schema_version)``
pairs instead of guessing.
"""

from __future__ import annotations

EVENT_SCHEMA_VERSION = 1

# Version of the read-only table/column contracts shared between services.
CONTRACT_VERSION = 1
