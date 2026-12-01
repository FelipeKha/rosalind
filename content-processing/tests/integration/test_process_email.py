from __future__ import annotations

import hashlib
import shutil
import subprocess
import uuid
from email.message import EmailMessage
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

from rosalind_content_processing.adapters.outbound.extraction.attachments import (
    InProcessAttachmentExtractor,
)
from rosalind_content_processing.adapters.outbound.extraction.html import (
    SelectolaxHtmlParser,
)
from rosalind_content_processing.adapters.outbound.extraction.mime import (
    StdlibMimeParser,
)
from rosalind_content_processing.adapters.outbound.persistence import (
    ContentUnitOfWork,
    create_session_factory,
)
from rosalind_content_processing.application.ports.environments import (
    DataEnvironment,
)
from rosalind_content_processing.application.services.process_email import (
    ProcessEmailService,
)
from rosalind_content_processing.application.services.reprocess import (
    ReprocessService,
)
from rosalind_content_processing.domain.profile import (
    ProcessingProfileSpec,
    build_profile_spec,
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]

_RAW = b"Subject: hi\r\nContent-Type: text/plain; charset=utf-8\r\n\r\nHello world\r\n"
_RAW_HASH = "sha256:" + hashlib.sha256(_RAW).hexdigest()

_SOURCE_EMAIL_DDL = """
CREATE SCHEMA IF NOT EXISTS source;
CREATE TABLE IF NOT EXISTS source.emails (
    id UUID PRIMARY KEY,
    source_account_id UUID NOT NULL,
    source_generation BIGINT NOT NULL,
    source_status TEXT NOT NULL,
    raw_object_key TEXT,
    raw_sha256 TEXT,
    raw_capture_status TEXT NOT NULL
);
"""


class DictRawReader:
    def __init__(self, objects: dict[str, bytes]) -> None:
        self._objects = objects

    def get(self, key: str) -> bytes:
        return self._objects[key]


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


def _apply_content_migrations(url: str) -> None:
    engine = create_engine(url)
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(PROJECT_ROOT / "migrations"))
    config.set_main_option("sqlalchemy.url", url)
    with engine.connect() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
    engine.dispose()


def _seed_source_email(
    url: str,
    *,
    resource_id: uuid.UUID,
    account_id: uuid.UUID,
    generation: int,
    raw_hash: str = _RAW_HASH,
    raw_key: str = "envs/x/raw/e1.eml",
) -> None:
    engine = create_engine(url)
    with engine.begin() as connection:
        connection.execute(text(_SOURCE_EMAIL_DDL))
        connection.execute(
            text(
                "INSERT INTO source.emails (id, source_account_id, "
                "source_generation, source_status, raw_object_key, raw_sha256, "
                "raw_capture_status) VALUES (:id, :account, :generation, "
                "'active', :raw_key, :hash, 'captured')"
            ),
            {
                "id": resource_id,
                "account": account_id,
                "generation": generation,
                "hash": raw_hash,
                "raw_key": raw_key,
            },
        )
    engine.dispose()


def _profile() -> ProcessingProfileSpec:
    return build_profile_spec(
        parser_name="stdlib-email",
        parser_version="stdlib-email/1",
        html_normaliser_version="selectolax/1",
        body_selection_version="textprep/1",
        attachment_extractor_versions={},
        limits={"max_message_bytes": 1024},
    )


def _profile_v2() -> ProcessingProfileSpec:
    return build_profile_spec(
        parser_name="stdlib-email",
        parser_version="stdlib-email/1",
        html_normaliser_version="selectolax/2",
        body_selection_version="textprep/1",
        attachment_extractor_versions={},
        limits={"max_message_bytes": 1024},
    )


def test_process_persists_body_run_and_content_ready() -> None:
    from testcontainers.community.postgres import PostgresContainer

    with PostgresContainer("postgres:16", driver="psycopg") as postgres:
        url = postgres.get_connection_url()
        _apply_content_migrations(url)
        resource_id = uuid.uuid4()
        account_id = uuid.uuid4()
        _seed_source_email(
            url, resource_id=resource_id, account_id=account_id, generation=1
        )
        factory = create_session_factory(url)
        environment = DataEnvironment(
            id=uuid.uuid4(),
            name="rosalind_env_test",
            database_url=url,
            object_prefix="envs/x",
            secret_namespace="rosalind/env/x",
        )
        service = ProcessEmailService(
            parser=StdlibMimeParser(),
            html_parser=SelectolaxHtmlParser(),
            raw_reader=DictRawReader({"envs/x/raw/e1.eml": _RAW}),
            attachment_extractor=InProcessAttachmentExtractor(max_output_chars=1000),
            max_message_bytes=1024,
            attachment_max_bytes=1024,
        )

        with ContentUnitOfWork(factory) as unit:
            outcome = service.process(
                uow=unit,
                environment=environment,
                resource_id=resource_id,
                expected_generation=1,
                expected_content_hash=_RAW_HASH,
                profile=_profile(),
            )
        assert outcome.status == "processed"
        assert outcome.extracted_content_id is not None

        with ContentUnitOfWork(factory) as unit:
            again = service.process(
                uow=unit,
                environment=environment,
                resource_id=resource_id,
                expected_generation=1,
                expected_content_hash=_RAW_HASH,
                profile=_profile(),
            )
        assert again.status == "already_processed"

        engine = create_engine(url)
        with engine.connect() as connection:
            body = connection.execute(
                text(
                    "SELECT normalised_text FROM content.extracted_contents "
                    "WHERE resource_id = :id AND source_generation = 1"
                ),
                {"id": resource_id},
            ).scalar_one()
            run_status = connection.execute(
                text("SELECT status FROM content.extraction_runs")
            ).scalar_one()
            content_count = connection.execute(
                text("SELECT count(*) FROM content.extracted_contents")
            ).scalar_one()
            outbox_count = connection.execute(
                text(
                    "SELECT count(*) FROM content.outbox_events "
                    "WHERE event_type = 'content.ready'"
                )
            ).scalar_one()
        engine.dispose()
        assert "Hello world" in body
        assert run_status == "completed"
        assert content_count == 1
        assert outbox_count == 1

        with ContentUnitOfWork(factory) as unit:
            stale = service.process(
                uow=unit,
                environment=environment,
                resource_id=resource_id,
                expected_generation=2,
                expected_content_hash=_RAW_HASH,
                profile=_profile(),
            )
        assert stale.status == "stale"


def test_process_extracts_text_attachment() -> None:
    from testcontainers.community.postgres import PostgresContainer

    message = EmailMessage()
    message["Subject"] = "with attachment"
    message.set_content("body here")
    message.add_attachment(
        b"attachment words",
        maintype="text",
        subtype="plain",
        filename="notes.txt",
    )
    raw = message.as_bytes()
    raw_hash = "sha256:" + hashlib.sha256(raw).hexdigest()

    with PostgresContainer("postgres:16", driver="psycopg") as postgres:
        url = postgres.get_connection_url()
        _apply_content_migrations(url)
        resource_id = uuid.uuid4()
        account_id = uuid.uuid4()
        _seed_source_email(
            url,
            resource_id=resource_id,
            account_id=account_id,
            generation=1,
            raw_hash=raw_hash,
            raw_key="envs/x/raw/e2.eml",
        )
        factory = create_session_factory(url)
        environment = DataEnvironment(
            id=uuid.uuid4(),
            name="rosalind_env_test",
            database_url=url,
            object_prefix="envs/x",
            secret_namespace="rosalind/env/x",
        )
        service = ProcessEmailService(
            parser=StdlibMimeParser(),
            html_parser=SelectolaxHtmlParser(),
            raw_reader=DictRawReader({"envs/x/raw/e2.eml": raw}),
            attachment_extractor=InProcessAttachmentExtractor(max_output_chars=1000),
            max_message_bytes=4096,
            attachment_max_bytes=4096,
        )

        with ContentUnitOfWork(factory) as unit:
            outcome = service.process(
                uow=unit,
                environment=environment,
                resource_id=resource_id,
                expected_generation=1,
                expected_content_hash=raw_hash,
                profile=_profile(),
            )
        assert outcome.status == "processed"
        assert outcome.attachment_count == 1

        engine = create_engine(url)
        with engine.connect() as connection:
            attachment_status = connection.execute(
                text("SELECT extraction_status FROM content.attachments")
            ).scalar_one()
            attachment_text = connection.execute(
                text(
                    "SELECT normalised_text FROM content.extracted_contents "
                    "WHERE content_kind = 'attachment_text'"
                )
            ).scalar_one()
            ready_count = connection.execute(
                text(
                    "SELECT count(*) FROM content.outbox_events "
                    "WHERE event_type = 'content.ready'"
                )
            ).scalar_one()
            run_status = connection.execute(
                text("SELECT status FROM content.extraction_runs")
            ).scalar_one()
        engine.dispose()
        assert attachment_status == "done"
        assert "attachment words" in attachment_text
        assert ready_count == 2
        assert run_status == "completed"


def test_reprocess_with_new_profile_creates_new_rows() -> None:
    from testcontainers.community.postgres import PostgresContainer

    with PostgresContainer("postgres:16", driver="psycopg") as postgres:
        url = postgres.get_connection_url()
        _apply_content_migrations(url)
        resource_id = uuid.uuid4()
        account_id = uuid.uuid4()
        _seed_source_email(
            url, resource_id=resource_id, account_id=account_id, generation=1
        )
        factory = create_session_factory(url)
        environment = DataEnvironment(
            id=uuid.uuid4(),
            name="rosalind_env_test",
            database_url=url,
            object_prefix="envs/x",
            secret_namespace="rosalind/env/x",
        )
        service = ProcessEmailService(
            parser=StdlibMimeParser(),
            html_parser=SelectolaxHtmlParser(),
            raw_reader=DictRawReader({"envs/x/raw/e1.eml": _RAW}),
            attachment_extractor=InProcessAttachmentExtractor(max_output_chars=1000),
            max_message_bytes=1024,
            attachment_max_bytes=1024,
        )
        with ContentUnitOfWork(factory) as unit:
            first = service.process(
                uow=unit,
                environment=environment,
                resource_id=resource_id,
                expected_generation=1,
                expected_content_hash=_RAW_HASH,
                profile=_profile(),
            )
        assert first.status == "processed"

        with ContentUnitOfWork(factory) as unit:
            outcome = ReprocessService(service).reprocess(
                uow=unit,
                environment=environment,
                source_profile_fingerprint=_profile().fingerprint,
                new_profile=_profile_v2(),
            )
        assert outcome.target_count == 1
        assert outcome.processed == 1

        engine = create_engine(url)
        with engine.connect() as connection:
            content_count = connection.execute(
                text(
                    "SELECT count(*) FROM content.extracted_contents "
                    "WHERE content_kind = 'email_body'"
                )
            ).scalar_one()
            run_count = connection.execute(
                text("SELECT count(*) FROM content.extraction_runs")
            ).scalar_one()
        engine.dispose()
        assert content_count == 2
        assert run_count == 2


def test_truncates_large_body_and_records_diagnostic() -> None:
    from testcontainers.community.postgres import PostgresContainer

    raw = (
        b"Subject: hi\r\n"
        b"Content-Type: text/plain; charset=utf-8\r\n\r\n"
        b"abcdefghijklmnopqrstuvwxyz"
    )
    raw_hash = "sha256:" + hashlib.sha256(raw).hexdigest()

    with PostgresContainer("postgres:16", driver="psycopg") as postgres:
        url = postgres.get_connection_url()
        _apply_content_migrations(url)
        resource_id = uuid.uuid4()
        account_id = uuid.uuid4()
        _seed_source_email(
            url,
            resource_id=resource_id,
            account_id=account_id,
            generation=1,
            raw_hash=raw_hash,
            raw_key="envs/x/raw/long.eml",
        )
        factory = create_session_factory(url)
        environment = DataEnvironment(
            id=uuid.uuid4(),
            name="rosalind_env_test",
            database_url=url,
            object_prefix="envs/x",
            secret_namespace="rosalind/env/x",
        )
        service = ProcessEmailService(
            parser=StdlibMimeParser(),
            html_parser=SelectolaxHtmlParser(),
            raw_reader=DictRawReader({"envs/x/raw/long.eml": raw}),
            attachment_extractor=InProcessAttachmentExtractor(max_output_chars=1000),
            max_message_bytes=1024,
            attachment_max_bytes=1024,
            max_extracted_text_chars=5,
        )
        with ContentUnitOfWork(factory) as unit:
            outcome = service.process(
                uow=unit,
                environment=environment,
                resource_id=resource_id,
                expected_generation=1,
                expected_content_hash=raw_hash,
                profile=_profile(),
            )
        assert outcome.status == "processed"

        engine = create_engine(url)
        with engine.connect() as connection:
            normalised = connection.execute(
                text(
                    "SELECT normalised_text FROM content.extracted_contents "
                    "WHERE content_kind = 'email_body'"
                )
            ).scalar_one()
            diagnostics = connection.execute(
                text(
                    "SELECT count(*) FROM content.extraction_errors "
                    "WHERE category = 'truncated_output'"
                )
            ).scalar_one()
        engine.dispose()
        assert len(normalised) <= 5
        assert diagnostics == 1
