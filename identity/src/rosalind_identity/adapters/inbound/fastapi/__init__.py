"""FastAPI authentication dependency."""

from rosalind_identity.adapters.inbound.fastapi.dependency import (
    bearer_scheme,
    require_principal,
)

__all__ = ["bearer_scheme", "require_principal"]
