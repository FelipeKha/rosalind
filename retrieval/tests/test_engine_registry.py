from __future__ import annotations

import uuid
from dataclasses import replace

from sqlalchemy.engine import Engine

from rosalind_retrieval.adapters.outbound.control.engine_registry import (
    EngineRegistry,
)
from rosalind_retrieval.application.ports import DataEnvironment

ENVIRONMENT_ID = uuid.uuid4()
_URL = "postgresql+psycopg://role:secret@tenant-db:5432/rosalind_env_a"


def _environment(version: str = "v1") -> DataEnvironment:
    return DataEnvironment(
        id=ENVIRONMENT_ID,
        database_url=_URL,
        credential_version=version,
    )


def test_same_environment_and_version_reuse_engine() -> None:
    registry = EngineRegistry()
    try:
        first = registry.session(_environment()).get_bind()
        second = registry.session(_environment()).get_bind()
        assert isinstance(first, Engine) and isinstance(second, Engine)
        assert first is second
    finally:
        registry.dispose()


def test_rotated_credential_uses_a_new_engine() -> None:
    registry = EngineRegistry()
    try:
        old = registry.session(_environment("v1")).get_bind()
        rotated = registry.session(_environment("v2")).get_bind()
        assert isinstance(old, Engine) and isinstance(rotated, Engine)
        assert old is not rotated
    finally:
        registry.dispose()


def test_cache_is_bounded_and_evicts_least_recently_used() -> None:
    registry = EngineRegistry(max_environments=2)
    environments = [
        replace(_environment(f"v{index}"), id=uuid.uuid4()) for index in range(3)
    ]
    try:
        first = registry.session(environments[0]).get_bind()
        registry.session(environments[1])
        registry.session(environments[2])
        assert isinstance(first, Engine)
        # The first entry was evicted, so requesting it again builds a new engine.
        rebuilt = registry.session(environments[0]).get_bind()
        assert rebuilt is not first
        assert len(registry._engines) == 2
    finally:
        registry.dispose()
