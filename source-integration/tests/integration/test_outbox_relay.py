from __future__ import annotations

import shutil
import subprocess
import uuid
from datetime import UTC, datetime, timedelta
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


class FailAlwaysPublisher:
    async def publish(self, event: dict[str, object]) -> None:
        raise RuntimeError("permanent outage")


class RecordingMetrics:
    def __init__(self) -> None:
        self.claimed: list[int] = []
        self.published: list[int] = []
        self.failed: list[int] = []
        self.quarantined: list[str] = []

    def outbox_claimed(self, count: int) -> None:
        self.claimed.append(count)

    def outbox_published(self, count: int) -> None:
        self.published.append(count)

    def outbox_failed(self, count: int) -> None:
        self.failed.append(count)

    def outbox_quarantined(self, reason: str) -> None:
        self.quarantined.append(reason)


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


def _enqueue(
    factory: sessionmaker[Session],
    environment_id: uuid.UUID,
    *,
    payload_extra: dict[str, object] | None = None,
) -> None:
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
        payload: dict[str, object] = {
            "environment_id": str(environment_id),
            "source_account_id": str(account.id),
            "resource_id": str(upsert.id),
            "source_object_id": "e1",
            "source_generation": upsert.source_generation,
            "raw_object_key": "envs/x/raw/e1.eml",
            "source_content_hash": "sha256:abc",
            "raw_size_bytes": 12,
        }
        if payload_extra is not None:
            payload.update(payload_extra)
        unit.outbox.enqueue(
            event_type="source.email.raw_captured",
            aggregate_type="email",
            aggregate_id=upsert.id,
            aggregate_generation=upsert.source_generation,
            payload=payload,
        )
        unit.commit()


def _outbox_state(url: str) -> dict[str, object]:
    engine = create_engine(url)
    with engine.connect() as connection:
        row = (
            connection.execute(
                text(
                    "SELECT attempt_count, last_error, last_error_code, "
                    "published_at, terminal_at FROM source.outbox_events"
                )
            )
            .mappings()
            .one()
        )
    engine.dispose()
    return dict(row)


async def test_relay_publishes_envelope_and_marks_delivered() -> None:
    from testcontainers.community.postgres import PostgresContainer

    with PostgresContainer("postgres:16", driver="psycopg") as postgres:
        url = postgres.get_connection_url()
        _migrate(url)
        factory = create_session_factory(url)
        environment_id = uuid.uuid4()
        _enqueue(factory, environment_id)

        publisher = CollectingPublisher()
        metrics = RecordingMetrics()
        relay = OutboxRelay(publisher, metrics=metrics)
        with SourceUnitOfWork(factory) as unit:
            published = await relay.relay(unit)
        assert published == 1
        assert metrics.claimed == [1]
        assert metrics.published == [1]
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

        state = _outbox_state(url)
        assert state["published_at"] is not None
        assert state["terminal_at"] is None


async def test_relay_isolates_transient_publish_failures() -> None:
    from testcontainers.community.postgres import PostgresContainer

    with PostgresContainer("postgres:16", driver="psycopg") as postgres:
        url = postgres.get_connection_url()
        _migrate(url)
        factory = create_session_factory(url)
        environment_id = uuid.uuid4()
        _enqueue(factory, environment_id)

        publisher = FailOncePublisher()
        relay = OutboxRelay(publisher, retry_base_seconds=0.0)
        with SourceUnitOfWork(factory) as unit:
            assert await relay.relay(unit) == 0

        state = _outbox_state(url)
        assert state["attempt_count"] == 1
        assert state["last_error"] == "temporary outage"
        assert state["last_error_code"] == "publish_failed"
        assert state["published_at"] is None
        assert state["terminal_at"] is None

        with SourceUnitOfWork(factory) as unit:
            assert await relay.relay(unit) == 1
        assert len(publisher.events) == 1


async def test_relay_quarantines_after_max_attempts() -> None:
    from testcontainers.community.postgres import PostgresContainer

    with PostgresContainer("postgres:16", driver="psycopg") as postgres:
        url = postgres.get_connection_url()
        _migrate(url)
        factory = create_session_factory(url)
        _enqueue(factory, uuid.uuid4())

        metrics = RecordingMetrics()
        relay = OutboxRelay(
            FailAlwaysPublisher(),
            max_attempts=1,
            retry_base_seconds=0.0,
            metrics=metrics,
        )
        with SourceUnitOfWork(factory) as unit:
            assert await relay.relay(unit) == 0

        state = _outbox_state(url)
        assert state["published_at"] is None
        assert state["terminal_at"] is not None
        assert state["last_error_code"] == "max_attempts"
        assert metrics.quarantined == ["max_attempts"]

        with SourceUnitOfWork(factory) as unit:
            assert await relay.relay(unit) == 0


async def test_relay_quarantines_invalid_event() -> None:
    from testcontainers.community.postgres import PostgresContainer

    with PostgresContainer("postgres:16", driver="psycopg") as postgres:
        url = postgres.get_connection_url()
        _migrate(url)
        factory = create_session_factory(url)
        with SourceUnitOfWork(factory) as unit:
            unit.outbox.enqueue(
                event_type="source.email.raw_captured",
                aggregate_type="email",
                aggregate_id=uuid.uuid4(),
                aggregate_generation=1,
                payload={"source_object_id": "e1", "source_generation": 1},
            )
            unit.commit()

        relay = OutboxRelay(CollectingPublisher())
        with SourceUnitOfWork(factory) as unit:
            assert await relay.relay(unit) == 0

        state = _outbox_state(url)
        assert state["terminal_at"] is not None
        assert state["last_error_code"] == "invalid_event"


async def test_claim_is_exclusive_until_commit() -> None:
    from testcontainers.community.postgres import PostgresContainer

    with PostgresContainer("postgres:16", driver="psycopg") as postgres:
        url = postgres.get_connection_url()
        _migrate(url)
        factory = create_session_factory(url)
        _enqueue(factory, uuid.uuid4())
        claimed_at = datetime.now(UTC)

        with SourceUnitOfWork(factory) as first:
            with SourceUnitOfWork(factory) as second:
                claimed = first.outbox.claim_batch(
                    worker_id="first", lease_seconds=60, now=claimed_at
                )
                assert len(claimed) == 1
                assert (
                    second.outbox.claim_batch(
                        worker_id="second", lease_seconds=60, now=claimed_at
                    )
                    == []
                )
            first.commit()
            with SourceUnitOfWork(factory) as third:
                # A committed lease is not reclaimable until it expires.
                assert (
                    third.outbox.claim_batch(
                        worker_id="third", lease_seconds=60, now=claimed_at
                    )
                    == []
                )
                assert (
                    len(
                        third.outbox.claim_batch(
                            worker_id="third",
                            lease_seconds=60,
                            now=claimed_at + timedelta(seconds=61),
                        )
                    )
                    == 1
                )
