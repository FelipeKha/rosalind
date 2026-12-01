from __future__ import annotations

from rosalind_database_management.adapters.outbound.advisory_lock import (
    migration_lock_key,
)


def test_lock_key_is_deterministic() -> None:
    assert migration_lock_key("rosalind_env_a") == migration_lock_key("rosalind_env_a")


def test_lock_key_differs_per_database() -> None:
    assert migration_lock_key("rosalind_env_a") != migration_lock_key("rosalind_env_b")


def test_lock_key_fits_signed_64_bit() -> None:
    for name in ("rosalind_env_a", "other", "", "x" * 100):
        key = migration_lock_key(name)
        assert -(2**63) <= key < 2**63
