from __future__ import annotations

import shutil
import subprocess
import uuid
from collections.abc import AsyncIterator, Sequence
from pathlib import Path
from typing import BinaryIO

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from rosalind_source_integration.adapters.outbound.persistence import (
    SourceUnitOfWork,
    create_session_factory,
)
from rosalind_source_integration.application.ports.environments import (
    DataEnvironment,
)
from rosalind_source_integration.application.services.raw_capture import (
    CaptureStatus,
    RawMessageCapture,
    RawMessageTooLarge,
)
from rosalind_source_integration.domain import SourceEmail

PROJECT_ROOT = Path(__file__).resolve().parents[2]

_ACTIVE_ENVIRONMENT = DataEnvironment(
    id=uuid.uuid4(),
    name="rosalind_env_test",
    database_url="unused",
    object_prefix="envs/test",
    secret_namespace="rosalind/env/test",
)


class FakeConnector:
    def __init__(self, payload: bytes) -> None:
        self._payload = payload

    async def download_raw_message(
        self, *, source_email_id: str, blob_id: str
    ) -> AsyncIterator[bytes]:
        del source_email_id, blob_id
        yield self._payload


class FakeStorage:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    def put(self, key: str, data: bytes) -> None:
        self.objects[key] = data

    def get(self, key: str) -> bytes:
        return self.objects[key]

    def download(self, key: str, dest: BinaryIO) -> None:
        dest.write(self.objects[key])

    def exists(self, key: str) -> bool:
        return key in self.objects

    def delete_objects(self, keys: Sequence[str]) -> None:
        for key in keys:
            self.objects.pop(key, None)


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


def _seed_email(factory: sessionmaker[Session], source_object_id: str) -> uuid.UUID:
    with SourceUnitOfWork(factory) as unit:
        account = unit.accounts.add(
            environment_id=_ACTIVE_ENVIRONMENT.id,
            source_type="stalwart_jmap",
            account_name="alice",
            endpoint_reference="http://stalwart",
            credential_secret_ref="secret/source/alice",
            provider_account_id=f"acc-{source_object_id}",
        )
        upsert = unit.emails.upsert_envelope(
            account.id,
            SourceEmail(source_object_id=source_object_id, blob_id="blob1"),
        )
        unit.commit()
        return upsert.id


async def test_capture_persists_object_marks_email_and_enqueues_event() -> None:
    from testcontainers.community.postgres import PostgresContainer

    with PostgresContainer("postgres:16", driver="psycopg") as postgres:
        url = postgres.get_connection_url()
        _migrate(url)
        factory = create_session_factory(url)
        email_id = _seed_email(factory, "e1")
        storage = FakeStorage()
        capture = RawMessageCapture(storage, max_message_bytes=1024)

        with SourceUnitOfWork(factory) as unit:
            outcome = await capture.capture(
                environment=_ACTIVE_ENVIRONMENT,
                connector=FakeConnector(b"Subject: hi\r\n\r\nbody"),
                uow=unit,
                email_id=email_id,
                expected_generation=1,
            )
        assert outcome.status is CaptureStatus.CAPTURED
        assert outcome.raw_object_key is not None
        assert outcome.raw_sha256 is not None
        assert storage.objects[outcome.raw_object_key] == b"Subject: hi\r\n\r\nbody"

        with SourceUnitOfWork(factory) as unit:
            again = await capture.capture(
                environment=_ACTIVE_ENVIRONMENT,
                connector=FakeConnector(b"Subject: hi\r\n\r\nbody"),
                uow=unit,
                email_id=email_id,
                expected_generation=1,
            )
        assert again.status is CaptureStatus.ALREADY_CAPTURED

        engine = create_engine(url)
        with engine.connect() as connection:
            capture_status = connection.execute(
                text("SELECT raw_capture_status FROM source.emails WHERE id = :id"),
                {"id": email_id},
            ).scalar_one()
            outbox_count = connection.execute(
                text(
                    "SELECT count(*) FROM source.outbox_events "
                    "WHERE event_type = 'source.email.raw_captured'"
                )
            ).scalar_one()
        engine.dispose()
        assert capture_status == "captured"
        assert outbox_count == 1


async def test_capture_fences_stale_generation_and_enforces_size() -> None:
    from testcontainers.community.postgres import PostgresContainer

    with PostgresContainer("postgres:16", driver="psycopg") as postgres:
        url = postgres.get_connection_url()
        _migrate(url)
        factory = create_session_factory(url)
        email_id = _seed_email(factory, "e2")
        storage = FakeStorage()
        capture = RawMessageCapture(storage, max_message_bytes=4)

        with SourceUnitOfWork(factory) as unit:
            stale = await capture.capture(
                environment=_ACTIVE_ENVIRONMENT,
                connector=FakeConnector(b"data"),
                uow=unit,
                email_id=email_id,
                expected_generation=99,
            )
        assert stale.status is CaptureStatus.STALE

        with SourceUnitOfWork(factory) as unit:
            with pytest.raises(RawMessageTooLarge):
                await capture.capture(
                    environment=_ACTIVE_ENVIRONMENT,
                    connector=FakeConnector(b"too large"),
                    uow=unit,
                    email_id=email_id,
                    expected_generation=1,
                )
        assert storage.objects == {}


async def test_capture_pending_processes_all_pending_emails() -> None:
    from testcontainers.community.postgres import PostgresContainer

    with PostgresContainer("postgres:16", driver="psycopg") as postgres:
        url = postgres.get_connection_url()
        _migrate(url)
        factory = create_session_factory(url)

        with SourceUnitOfWork(factory) as unit:
            account = unit.accounts.add(
                environment_id=_ACTIVE_ENVIRONMENT.id,
                source_type="stalwart_jmap",
                account_name="alice",
                endpoint_reference="http://stalwart",
                credential_secret_ref="secret/source/alice",
                provider_account_id="acc-pending",
            )
            unit.emails.upsert_envelope(
                account.id, SourceEmail(source_object_id="pe1", blob_id="b1")
            )
            unit.emails.upsert_envelope(
                account.id, SourceEmail(source_object_id="pe2", blob_id="b2")
            )
            unit.commit()
            account_id = account.id

        storage = FakeStorage()
        capture = RawMessageCapture(storage, max_message_bytes=1024)
        with SourceUnitOfWork(factory) as unit:
            outcome = await capture.capture_pending(
                environment=_ACTIVE_ENVIRONMENT,
                connector=FakeConnector(b"raw message"),
                uow=unit,
                account_id=account_id,
                limit=10,
            )
        assert outcome.captured == 2
        assert len(storage.objects) == 2
