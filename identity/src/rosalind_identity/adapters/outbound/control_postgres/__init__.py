"""Control-plane (``control`` schema) identity repositories."""

from rosalind_identity.adapters.outbound.control_postgres.repositories import (
    ControlAccountRepository,
    ControlEnvironmentRepository,
)

__all__ = ["ControlAccountRepository", "ControlEnvironmentRepository"]
