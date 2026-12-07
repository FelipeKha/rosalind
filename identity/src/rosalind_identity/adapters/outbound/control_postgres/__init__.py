"""Control-plane (``control`` schema) identity repositories."""

from rosalind_identity.adapters.outbound.control_postgres.repositories import (
    ControlAccountRepository,
    ControlEnvironmentRepository,
    ControlMailEnvironmentRepository,
)

__all__ = [
    "ControlAccountRepository",
    "ControlEnvironmentRepository",
    "ControlMailEnvironmentRepository",
]
