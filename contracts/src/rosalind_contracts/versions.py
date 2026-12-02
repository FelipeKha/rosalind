"""Version constants for the shared contracts.

Bump ``EVENT_SCHEMA_VERSION`` only for a breaking wire change; additive fields
keep the same version. Consumers reject unknown ``(event_type, schema_version)``
pairs instead of guessing.
"""

from __future__ import annotations

EVENT_SCHEMA_VERSION = 1

# Version of the read-only table/column contracts shared between services.
CONTRACT_VERSION = 2

# Version of the retrieval <-> RAG service wire contract. Bump only for a
# breaking change; additive fields keep the same version.
RETRIEVAL_API_VERSION = 1
