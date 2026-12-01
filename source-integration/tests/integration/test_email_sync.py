from __future__ import annotations

import shutil
import subprocess
import uuid
from collections.abc import Sequence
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
from rosalind_source_integration.application.services.email_sync import (
    EmailSyncService,
)
from rosalind_source_integration.domain import (
    EmailPage,
    SourceChangePage,
    SourceEmail,
    SourceMailbox,
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class FakeSyncConnector:
    def __init__(
        self,
        *,
        mailboxes: Sequence[SourceMailbox],
        state: str,
        emails: dict[str, SourceEmail],
        initial_ids: Sequence[str],
        changes: dict[str, SourceChangePage],
    ) -> None:
        self._mailboxes = mailboxes
        self._state = state
        self._emails = emails
        self._initial_ids = list(initial_ids)
        self._changes = changes

    async def get_mailboxes(self) -> Sequence[SourceMailbox]:
        return self._mailboxes

    async def get_email_state(self) -> str:
        return self._state

    async def list_emails(self, *, position: int, limit: int) -> EmailPage:
        ids = self._initial_ids[position : position + limit]
        return EmailPage(
            source_ids=tuple(ids),
            position=position,
            total=len(self._initial_ids),
            query_state=None,
        )

    async def get_emails(self, source_ids: Sequence[str]) -> Sequence[SourceEmail]:
        return [self._emails[sid] for sid in source_ids if sid in self._emails]

    async def get_email_changes(self, since_state: str) -> SourceChangePage:
        return self._changes[since_state]


def _no_change_page(state: str) -> SourceChangePage:
    return SourceChangePage(
        object_type="Email",
        created=(),
        updated=(),
        destroyed=(),
        old_state=state,
        new_state=state,
        has_more_changes=False,
    )


def _email(source_id: str, blob_id: str) -> SourceEmail:
    return SourceEmail(
        source_object_id=source_id,
        blob_id=blob_id,
        mailbox_ids=frozenset({"mb1"}),
        subject=f"subject-{source_id}",
    )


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


def _account(factory: sessionmaker[Session], environment_id: uuid.UUID) -> uuid.UUID:
    with SourceUnitOfWork(factory) as unit:
        account = unit.accounts.add(
            environment_id=environment_id,
            source_type="stalwart_jmap",
            account_name="alice",
            endpoint_reference="http://stalwart",
            credential_secret_ref="secret/source/alice",
            provider_account_id="acc1",
        )
        unit.commit()
        return account.id


async def test_initial_sync_persists_emails_mailboxes_and_checkpoint() -> None:
    from testcontainers.community.postgres import PostgresContainer

    with PostgresContainer("postgres:16", driver="psycopg") as postgres:
        url = postgres.get_connection_url()
        _migrate(url)
        factory = create_session_factory(url)
        environment_id = uuid.uuid4()
        account_id = _account(factory, environment_id)

        connector = FakeSyncConnector(
            mailboxes=[
                SourceMailbox(source_object_id="mb1", name="Inbox", role="inbox")
            ],
            state="S0",
            emails={"e1": _email("e1", "b1"), "e2": _email("e2", "b2")},
            initial_ids=["e1", "e2"],
            changes={"S0": _no_change_page("S0")},
        )
        service = EmailSyncService(page_limit=1)

        with SourceUnitOfWork(factory) as unit:
            outcome = await service.initial_sync(
                unit, connector, account_id=account_id, environment_id=environment_id
            )
        assert outcome.created == 2
        assert outcome.mailbox_count == 1

        engine = create_engine(url)
        with engine.connect() as connection:
            emails = (
                connection.execute(text("SELECT raw_capture_status FROM source.emails"))
                .scalars()
                .all()
            )
            memberships = connection.execute(
                text("SELECT count(*) FROM source.email_mailboxes")
            ).scalar_one()
            state, sync_status = connection.execute(
                text(
                    "SELECT state_token, initial_sync_status "
                    "FROM source.source_sync_states"
                )
            ).one()
        engine.dispose()
        assert emails == ["pending", "pending"]
        assert memberships == 2
        assert state == "S0"
        assert sync_status == "completed"


async def test_incremental_sync_applies_create_and_destroy() -> None:
    from testcontainers.community.postgres import PostgresContainer

    with PostgresContainer("postgres:16", driver="psycopg") as postgres:
        url = postgres.get_connection_url()
        _migrate(url)
        factory = create_session_factory(url)
        environment_id = uuid.uuid4()
        account_id = _account(factory, environment_id)

        initial = FakeSyncConnector(
            mailboxes=[SourceMailbox(source_object_id="mb1", name="Inbox")],
            state="S0",
            emails={"e1": _email("e1", "b1")},
            initial_ids=["e1"],
            changes={"S0": _no_change_page("S0")},
        )
        with SourceUnitOfWork(factory) as unit:
            await EmailSyncService().initial_sync(
                unit, initial, account_id=account_id, environment_id=environment_id
            )

        incremental = FakeSyncConnector(
            mailboxes=[],
            state="S0",
            emails={"e2": _email("e2", "b2")},
            initial_ids=[],
            changes={
                "S0": SourceChangePage(
                    object_type="Email",
                    created=("e2",),
                    updated=(),
                    destroyed=("e1",),
                    old_state="S0",
                    new_state="S1",
                    has_more_changes=False,
                )
            },
        )
        with SourceUnitOfWork(factory) as unit:
            outcome = await EmailSyncService().sync_email_changes(
                unit, incremental, account_id=account_id, environment_id=environment_id
            )
        assert outcome.created == 1
        assert outcome.destroyed == 1

        engine = create_engine(url)
        with engine.connect() as connection:
            statuses: dict[str, str] = dict(
                connection.execute(
                    text("SELECT source_email_id, source_status FROM source.emails")
                ).all()
            )
            tombstones = connection.execute(
                text("SELECT count(*) FROM source.deletion_tombstones")
            ).scalar_one()
            destroyed_events = connection.execute(
                text(
                    "SELECT count(*) FROM source.outbox_events "
                    "WHERE event_type = 'source.email.destroyed'"
                )
            ).scalar_one()
            state = connection.execute(
                text("SELECT state_token FROM source.source_sync_states")
            ).scalar_one()
        engine.dispose()
        assert statuses == {"e1": "deleted", "e2": "active"}
        assert tombstones == 1
        assert destroyed_events == 1
        assert state == "S1"
