"""Read-only source-to-resource mapping diagnostics for an isolated test environment."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any, Literal

import psycopg
from psycopg.rows import dict_row

Readiness = Literal["missing", "pending", "ready", "failed", "deleted"]

DIAGNOSTIC_SQL = """
WITH target AS (
    SELECT
        e.id AS resource_id,
        e.source_email_id,
        e.source_generation,
        e.source_status,
        e.raw_capture_status
    FROM source.emails AS e
    WHERE e.source_account_id = %s
      AND e.source_email_id = ANY(%s)
),
extraction AS (
    SELECT
        er.resource_id,
        bool_or(er.status IN ('completed', 'partial')) AS ready,
        bool_or(er.status = 'failed') AS failed,
        (array_agg(er.last_error_category ORDER BY er.created_at DESC))[1]
            AS error_category
    FROM content.extraction_runs AS er
    JOIN target AS t
      ON t.resource_id = er.resource_id
     AND t.source_generation = er.source_generation
    GROUP BY er.resource_id
),
indexing_errors AS (
    SELECT
        ir.resource_id,
        bool_or(ir.status = 'failed') AS failed,
        (array_agg(ir.error_code ORDER BY ir.created_at DESC))[1] AS error_code
    FROM indexing.indexing_runs AS ir
    JOIN target AS t
      ON t.resource_id = ir.resource_id
     AND t.source_generation = ir.source_generation
    GROUP BY ir.resource_id
)
SELECT
    t.source_email_id,
    t.resource_id::text AS resource_id,
    t.source_generation,
    t.source_status,
    t.raw_capture_status,
    x.ready AS extraction_ready,
    x.failed AS extraction_failed,
    x.error_category AS extraction_error,
    s.availability_status AS index_availability,
    s.current_generation AS index_generation,
    ix.failed AS indexing_failed,
    ix.error_code AS indexing_error
FROM target AS t
LEFT JOIN extraction AS x ON x.resource_id = t.resource_id
LEFT JOIN indexing.resource_index_state AS s ON s.resource_id = t.resource_id
LEFT JOIN indexing_errors AS ix ON ix.resource_id = t.resource_id
"""


class DiagnosticError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class DiagnosticSettings:
    database_url: str
    source_account_id: str


@dataclass(frozen=True, slots=True)
class MessageState:
    source_email_id: str
    resource_id: str | None
    state: Readiness
    source_generation: int | None = None
    error: str | None = None


def normalize_state(source_email_id: str, row: dict[str, Any] | None) -> MessageState:
    if row is None:
        return MessageState(source_email_id, None, "missing")
    resource_id = str(row["resource_id"])
    if row.get("source_status") == "deleted":
        return MessageState(
            source_email_id, resource_id, "deleted", error="source deleted"
        )
    if row.get("raw_capture_status") == "failed":
        return MessageState(
            source_email_id, resource_id, "failed", error="raw capture failed"
        )
    if row.get("raw_capture_status") == "pending":
        return MessageState(source_email_id, resource_id, "pending")
    if row.get("extraction_failed") and not row.get("extraction_ready"):
        return MessageState(
            source_email_id,
            resource_id,
            "failed",
            error=str(row.get("extraction_error") or "extraction failed"),
        )
    if not row.get("extraction_ready"):
        return MessageState(source_email_id, resource_id, "pending")
    generation = row.get("source_generation")
    if row.get("indexing_failed") and (
        row.get("index_generation") != generation
        or row.get("index_availability") != "active"
    ):
        return MessageState(
            source_email_id,
            resource_id,
            "failed",
            error=str(row.get("indexing_error") or "indexing failed"),
        )
    if (
        row.get("index_availability") != "active"
        or row.get("index_generation") != generation
    ):
        return MessageState(source_email_id, resource_id, "pending")
    return MessageState(
        source_email_id,
        resource_id,
        "ready",
        source_generation=generation,
    )


class DiagnosticClient:
    def __init__(self, settings: DiagnosticSettings) -> None:
        self._settings = settings
        self._source_account_id = uuid.UUID(settings.source_account_id)

    def lookup(self, source_email_ids: list[str]) -> dict[str, MessageState]:
        if not source_email_ids:
            return {}
        try:
            with psycopg.connect(
                self._settings.database_url,
                row_factory=dict_row,
            ) as connection:
                connection.read_only = True
                with connection.cursor() as cursor:
                    cursor.execute("SET LOCAL statement_timeout = '15s'")
                    cursor.execute(
                        DIAGNOSTIC_SQL,
                        (self._source_account_id, source_email_ids),
                    )
                    rows = {
                        str(row["source_email_id"]): row for row in cursor.fetchall()
                    }
        except psycopg.Error as exc:
            raise DiagnosticError(
                f"read-only ingestion diagnostic failed: {type(exc).__name__}"
            ) from exc
        return {
            source_id: normalize_state(source_id, rows.get(source_id))
            for source_id in source_email_ids
        }
