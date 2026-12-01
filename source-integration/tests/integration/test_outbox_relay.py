from __future__ import annotations

import shutil
import subprocess
import uuid
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from rosalind_source_integration.adapters.outbound.persistence import (
    SourceUnitOfWork,
    create_session_factory,
)
from rosalind_source_integration.application.services.outbox_relay import OutboxRelay
from rosalind_source_integration.domain import SourceEmail

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class CollectingPublisher:
    def __init__(self) -> None:
        self.events: list[dict[str, object]] = []

    async def publish(self, event: dict[str, object]) -> None:
        self.events.append(event)


class FailOncePublisher:
    def __init__(self) -> None:
        self.calls = 0
        self.events: list[dict[str, object]] = []

    async def publish(self, event: dict[str, object]) -> None:
        self.calls += 1
        if self.calls == 1:
            raise RuntimeError("temporary outage")
        self.events.append(event)


def _docker_available() -> bool:
    if shutil.which("docker") is None:
        return False
    try:
        result = subprocess.run(
            ["docker", "info"], capture_output=True, timeout=10, check=False
        )
    except OSError, subprocess.SubprocessError:
        return False
    return result.returncode == 0


pytestmark = pytest.mark.skipif(
    not _docker_available(), reason="Docker daemon is not available"
)


def _migrate(url: str) -> None:
    engine = create_engine(url)
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(PROJECT_ROOT / "migrations"))
    config.set_main_option("sqlalchemy.url", url)
    with engine.connect() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
    engine.dispose()


def _enqueue(factory: sessionmaker[Session], environment_id: uuid.UUID) -> None:
    with SourceUnitOfWork(factory) as unit:
        account = unit.accounts.add(
            environment_id=environment_id,
            source_type="stalwart_jmap",
            account_name="alice",
            endpoint_reference="http://stalwart",
            credential_secret_ref="secret/source/alice",
            provider_account_id="acc1",
        )
        upsert = unit.emails.upsert_envelope(
            account.id, SourceEmail(source_object_id="e1", blob_id="blob1")
        )
        unit.outbox.enqueue(
            event_type="source.email.raw_captured",
            aggregate_type="email",
            aggregate_id=upsert.id,
            aggregate_generation=upsert.source_generation,
            payload={
                "environment_id": str(environment_id),
                "source_account_id": str(account.id),
                "resource_id": str(upsert.id),
                "source_object_id": "e1",
                "source_generation": upsert.source_generation,
                "raw_object_key": "envs/x/raw/e1.eml",
                "source_content_hash": "sha256:abc",
                "raw_size_bytes": 12,
            },
        )
        unit.commit()


async def test_relay_publishes_envelope_and_marks_delivered() -> None:
    from testcontainers.community.postgres import PostgresContainer

    with PostgresContainer("postgres:16", driver="psycopg") as postgres:
        url = postgres.get_connection_url()
        _migrate(url)
        factory = create_session_factory(url)
        environment_id = uuid.uuid4()
        _enqueue(factory, environment_id)

        publisher = CollectingPublisher()
        relay = OutboxRelay(publisher)
        with SourceUnitOfWork(factory) as unit:
            published = await relay.relay(unit)
        assert published == 1
        assert len(publisher.events) == 1
        event = publisher.events[0]
        assert event["event_type"] == "source.email.raw_captured"
        assert event["environment_id"] == str(environment_id)
        payload = event["payload"]
        assert isinstance(payload, dict)
        assert payload["raw_object_key"] == "envs/x/raw/e1.eml"
        assert "environment_id" not in payload

        with SourceUnitOfWork(factory) as unit:
            again = await relay.relay(unit)
        assert again == 0

        engine = create_engine(url)
        with engine.connect() as connection:
            published_at = connection.execute(
                text("SELECT published_at FROM source.outbox_events")
            ).scalar_one()
        engine.dispose()
        assert published_at is not None


async def test_relay_isolates_publish_failures() -> None:
    from testcontainers.community.postgres import PostgresContainer

    with PostgresContainer("postgres:16", driver="psycopg") as postgres:
        url = postgres.get_connection_url()
        _migrate(url)
        factory = create_session_factory(url)
        environment_id = uuid.uuid4()
        _enqueue(factory, environment_id)

        publisher = FailOncePublisher()
        relay = OutboxRelay(publisher)
        with SourceUnitOfWork(factory) as unit:
            assert await relay.relay(unit) == 0

        engine = create_engine(url)
        with engine.connect() as connection:
            attempt_count, last_error, published_at = connection.execute(
                text(
                    "SELECT attempt_count, last_error, published_at "
                    "FROM source.outbox_events"
                )
            ).one()
        engine.dispose()
        assert attempt_count == 1
        assert last_error == "temporary outage"
        assert published_at is None

        with SourceUnitOfWork(factory) as unit:
            assert await relay.relay(unit) == 1
        assert len(publisher.events) == 1
