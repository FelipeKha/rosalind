from __future__ import annotations

import shutil
import subprocess
import uuid
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

from rosalind_source_integration.adapters.outbound.persistence import (
    SourceUnitOfWork,
    create_session_factory,
)
from rosalind_source_integration.domain import (
    SourceAddress,
    SourceEmail,
    SourceMailbox,
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]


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


def _email() -> SourceEmail:
    return SourceEmail(
        source_object_id="e1",
        source_thread_id="t1",
        blob_id="blob1",
        rfc_message_id="<m1@example.test>",
        mailbox_ids=frozenset({"mb1"}),
        keywords={"$seen": True},
        subject="subject",
        from_=(SourceAddress(name="Alice", email="alice@example.test"),),
        to=(SourceAddress(name="Bob", email="bob@example.test"),),
    )


def test_email_envelope_lifecycle_and_outbox() -> None:
    from testcontainers.community.postgres import PostgresContainer

    with PostgresContainer("postgres:16", driver="psycopg") as postgres:
        url = postgres.get_connection_url()
        _migrate(url)
        factory = create_session_factory(url)
        environment_id = uuid.uuid4()

        with SourceUnitOfWork(factory) as unit:
            account = unit.accounts.add(
                environment_id=environment_id,
                source_type="stalwart_jmap",
                account_name="alice",
                endpoint_reference="http://stalwart",
                credential_secret_ref="secret/source/alice",
                provider_account_id="acc1",
            )
            account_id = account.id
            mailbox_ids = unit.mailboxes.upsert_many(
                account_id,
                [SourceMailbox(source_object_id="mb1", name="Inbox", role="inbox")],
            )
            unit.sync_states.upsert(
                source_account_id=account_id,
                object_type="Email",
                state_token="S0",
                initial_sync_status="running",
            )

            first = unit.emails.upsert_envelope(
                account_id, _email(), content_fingerprint="sha256:a"
            )
            assert first.created is True
            assert first.source_generation == 1
            unit.emails.replace_mailboxes(first.id, [mailbox_ids["mb1"]])
            unit.outbox.enqueue(
                event_type="source.email.raw_captured",
                aggregate_type="email",
                aggregate_id=first.id,
                aggregate_generation=1,
                payload={"source_generation": 1},
            )
            unit.commit()

        with SourceUnitOfWork(factory) as unit:
            same = unit.emails.upsert_envelope(
                account_id, _email(), content_fingerprint="sha256:a"
            )
            assert same.created is False
            assert same.source_generation == 1

            changed = unit.emails.upsert_envelope(
                account_id, _email(), content_fingerprint="sha256:b"
            )
            assert changed.source_generation == 2

            unit.emails.mark_raw_captured(
                changed.id,
                raw_object_key="env/raw/e1.eml",
                raw_sha256="sha256:b",
            )
            state = unit.sync_states.get(account_id, "Email")
            assert state is not None
            assert state.state_token == "S0"

            pending = unit.outbox.list_pending()
            assert len(pending) == 1
            assert pending[0].event_type == "source.email.raw_captured"

            generation = unit.emails.mark_destroyed(changed.id, reason="destroyed")
            assert generation == 3
            unit.commit()

        engine = create_engine(url)
        with engine.connect() as connection:
            tombstones = connection.execute(
                text("SELECT count(*) FROM source.deletion_tombstones")
            ).scalar_one()
            memberships = connection.execute(
                text("SELECT count(*) FROM source.email_mailboxes")
            ).scalar_one()
        assert tombstones == 1
        assert memberships == 1
        engine.dispose()
