from __future__ import annotations

import shutil
import subprocess
import uuid
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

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


def test_content_migration_creates_schema_and_tables() -> None:
    from testcontainers.community.postgres import PostgresContainer

    with PostgresContainer("postgres:16", driver="psycopg") as postgres:
        url = postgres.get_connection_url()
        engine = create_engine(url)
        config = Config(str(PROJECT_ROOT / "alembic.ini"))
        config.set_main_option("script_location", str(PROJECT_ROOT / "migrations"))
        config.set_main_option("sqlalchemy.url", url)
        with engine.connect() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, "head")

        tables = set(inspect(engine).get_table_names(schema="content"))
        assert {
            "processing_profiles",
            "extraction_runs",
            "attachments",
            "extracted_contents",
            "extraction_errors",
            "outbox_events",
            "purge_state",
            "alembic_version",
        } <= tables

        profile_id = uuid.uuid4()
        run_id = uuid.uuid4()
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO content.processing_profiles ("
                    "id, fingerprint, parser_name, parser_version, "
                    "html_normaliser_version, body_selection_version, "
                    "attachment_extractor_versions, limits, created_at"
                    ") VALUES (:id, 'fp-1', 'stdlib-email', '1', '1', '1', "
                    "'{}', '{}', now())"
                ),
                {"id": profile_id},
            )
            connection.execute(
                text(
                    "INSERT INTO content.extraction_runs ("
                    "id, resource_id, source_account_id, source_generation, "
                    "processing_profile_id, status, attempt_count, "
                    "created_at, updated_at"
                    ") VALUES (:id, :resource, :account, 1, :profile, 'pending', "
                    "0, now(), now())"
                ),
                {
                    "id": run_id,
                    "resource": uuid.uuid4(),
                    "account": uuid.uuid4(),
                    "profile": profile_id,
                },
            )
        with engine.connect() as connection:
            count = connection.execute(
                text("SELECT count(*) FROM content.extraction_runs")
            ).scalar_one()
        assert count == 1
        engine.dispose()
