from __future__ import annotations

import shutil
import subprocess
import uuid
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

from rosalind_content_processing.adapters.outbound.persistence import (
    ContentUnitOfWork,
    create_session_factory,
)
from rosalind_content_processing.application.ports.environments import (
    DataEnvironment,
)
from rosalind_content_processing.application.services.purge_content import (
    PurgeContentService,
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


def _apply_content_migrations(url: str) -> None:
    engine = create_engine(url)
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(PROJECT_ROOT / "migrations"))
    config.set_main_option("sqlalchemy.url", url)
    with engine.connect() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
    engine.dispose()


def _seed(url: str) -> uuid.UUID:
    resource_id = uuid.uuid4()
    account_id = uuid.uuid4()
    profile_id = uuid.uuid4()
    run_id = uuid.uuid4()
    attachment_id = uuid.uuid4()
    engine = create_engine(url)
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO content.processing_profiles (id, fingerprint, "
                "parser_name, parser_version, html_normaliser_version, "
                "body_selection_version, attachment_extractor_versions, limits, "
                "created_at) VALUES (:id, 'fp', 'p', '1', '1', '1', '{}', '{}', now())"
            ),
            {"id": profile_id},
        )
        connection.execute(
            text(
                "INSERT INTO content.extraction_runs (id, resource_id, "
                "source_account_id, source_generation, processing_profile_id, "
                "status, attempt_count, created_at, updated_at) VALUES "
                "(:id, :resource, :account, 2, :profile, 'completed', 1, now(), now())"
            ),
            {
                "id": run_id,
                "resource": resource_id,
                "account": account_id,
                "profile": profile_id,
            },
        )
        connection.execute(
            text(
                "INSERT INTO content.attachments (id, resource_id, "
                "source_generation, part_id, part_index, size_bytes, sha256, "
                "extraction_status, truncated, created_at, updated_at) VALUES "
                "(:id, :resource, 2, 'part-0', 0, 3, 'sha', 'done', false, "
                "now(), now())"
            ),
            {"id": attachment_id, "resource": resource_id},
        )
        connection.execute(
            text(
                "INSERT INTO content.extracted_contents (id, extraction_run_id, "
                "resource_id, source_generation, processing_profile_id, content_kind, "
                "attachment_id, original_content_hash, extracted_content_hash, "
                "is_active, created_at) VALUES (:id, :run, :resource, 2, :profile, "
                "'email_body', NULL, 'h', 'h', true, now())"
            ),
            {
                "id": uuid.uuid4(),
                "run": run_id,
                "resource": resource_id,
                "profile": profile_id,
            },
        )
        connection.execute(
            text(
                "INSERT INTO content.extracted_contents (id, extraction_run_id, "
                "resource_id, source_generation, processing_profile_id, content_kind, "
                "attachment_id, original_content_hash, extracted_content_hash, "
                "is_active, created_at) VALUES (:id, :run, :resource, 2, :profile, "
                "'attachment_text', :attachment, 'h', 'h', true, now())"
            ),
            {
                "id": uuid.uuid4(),
                "run": run_id,
                "resource": resource_id,
                "profile": profile_id,
                "attachment": attachment_id,
            },
        )
        connection.execute(
            text(
                "INSERT INTO content.extraction_errors (id, extraction_run_id, "
                "category, terminal, created_at) VALUES "
                "(:id, :run, 'test', false, now())"
            ),
            {"id": uuid.uuid4(), "run": run_id},
        )
    engine.dispose()
    return resource_id


def test_purge_removes_content_and_records_completion() -> None:
    from testcontainers.community.postgres import PostgresContainer

    with PostgresContainer("postgres:16", driver="psycopg") as postgres:
        url = postgres.get_connection_url()
        _apply_content_migrations(url)
        resource_id = _seed(url)
        factory = create_session_factory(url)
        environment = DataEnvironment(
            id=uuid.uuid4(),
            name="rosalind_env_test",
            database_url=url,
            object_prefix="envs/x",
            secret_namespace="rosalind/env/x",
        )

        with ContentUnitOfWork(factory) as unit:
            outcome = PurgeContentService().purge(
                uow=unit,
                environment=environment,
                resource_id=resource_id,
                source_generation=2,
                reason="destroyed",
            )
        assert outcome.status == "completed"

        engine = create_engine(url)
        with engine.connect() as connection:
            counts = {
                table: connection.execute(
                    text(f"SELECT count(*) FROM content.{table}")
                ).scalar_one()
                for table in (
                    "extracted_contents",
                    "attachments",
                    "extraction_runs",
                    "extraction_errors",
                )
            }
            purge_status = connection.execute(
                text("SELECT status FROM content.purge_state")
            ).scalar_one()
            deleted_events = connection.execute(
                text(
                    "SELECT count(*) FROM content.outbox_events "
                    "WHERE event_type = 'content.resource.deleted'"
                )
            ).scalar_one()
        engine.dispose()
        assert counts == {
            "extracted_contents": 0,
            "attachments": 0,
            "extraction_runs": 0,
            "extraction_errors": 0,
        }
        assert purge_status == "completed"
        assert deleted_events == 1

        # Idempotent: a second purge does not error and keeps one state row.
        with ContentUnitOfWork(factory) as unit:
            PurgeContentService().purge(
                uow=unit,
                environment=environment,
                resource_id=resource_id,
                source_generation=2,
                reason="destroyed",
            )
        engine = create_engine(url)
        with engine.connect() as connection:
            purge_rows = connection.execute(
                text("SELECT count(*) FROM content.purge_state")
            ).scalar_one()
        engine.dispose()
        assert purge_rows == 1
