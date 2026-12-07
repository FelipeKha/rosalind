"""Ports for provisioning a mail environment's persistence.

Each mail environment gets its own PostgreSQL database (with a dedicated role)
and its own S3 bucket. The adapter returns stable locators and secret
references; it never returns credential values to the application layer.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Protocol

__all__ = ["BucketAdmin", "MailPersistence", "MailPersistenceProvisioner"]


class BucketAdmin(Protocol):
    def ensure_bucket(self, name: str) -> None: ...

    def delete_bucket(self, name: str) -> None: ...


@dataclass(frozen=True, slots=True)
class MailPersistence:
    postgres_cluster_id: str
    database_name: str
    database_secret_ref: str
    s3_bucket: str
    s3_secret_ref: str
    object_prefix: str


class MailPersistenceProvisioner(Protocol):
    def provision(self, *, environment_id: uuid.UUID) -> MailPersistence:
        """Create or adopt the environment's database, role and bucket."""

    def deprovision(
        self, *, environment_id: uuid.UUID, persistence: MailPersistence
    ) -> None:
        """Delete the environment's database, role and bucket.

        Callers must apply the retention policy before invoking this.
        """
