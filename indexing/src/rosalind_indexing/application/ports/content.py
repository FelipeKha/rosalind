"""Read-only content/metadata access for indexing.

The indexing service resolves the exact extracted-content version and the
source email metadata needed to build contextual chunk prefixes. Both are read
through the shared column contracts; indexing never writes outside its schema.
"""

from __future__ import annotations

import uuid
from typing import Protocol

from rosalind_contracts import (
    AttachmentRef,
    IndexableContentRef,
    IndexingSourceEmailRef,
)


class ContentReader(Protocol):
    def get_email(self, resource_id: uuid.UUID) -> IndexingSourceEmailRef | None: ...

    def get_content(self, content_id: uuid.UUID) -> IndexableContentRef | None: ...

    def get_attachment(self, attachment_id: uuid.UUID) -> AttachmentRef | None: ...
