"""SQL adapter for content-free ingestion progress counts."""

from __future__ import annotations

from sqlalchemy import text

from rosalind_retrieval.adapters.outbound.control.engine_registry import EngineRegistry
from rosalind_retrieval.application.ports import DataEnvironment, IngestionCounts

__all__ = ["SqlIngestionStatusReader"]

_COUNTS_SQL = text(
    "SELECT "
    "(SELECT count(*) FROM source.emails e "
    "JOIN source.source_accounts sa ON sa.id = e.source_account_id "
    "WHERE sa.connection_status = 'active' AND e.deleted_at IS NULL) "
    "AS emails_captured, "
    "(SELECT count(*) FROM content.extracted_contents c "
    "WHERE c.is_active = true) AS contents_extracted, "
    "(SELECT count(*) FROM indexing.resource_index_state r "
    "WHERE r.availability_status = 'active') AS resources_indexed, "
    "(SELECT count(*) FROM indexing.chunks ch "
    "JOIN indexing.resource_index_state r ON r.resource_id = ch.resource_id "
    "AND r.current_generation = ch.source_generation "
    "WHERE r.availability_status = 'active') AS chunks_indexed"
)


class SqlIngestionStatusReader:
    def __init__(self, engines: EngineRegistry) -> None:
        self._engines = engines

    def counts(self, environment: DataEnvironment) -> IngestionCounts:
        session = self._engines.session(environment)
        try:
            session.execute(text("SET TRANSACTION READ ONLY"))
            row = session.execute(_COUNTS_SQL).mappings().one()
        finally:
            session.close()
        return IngestionCounts(
            emails_captured=int(row["emails_captured"]),
            contents_extracted=int(row["contents_extracted"]),
            resources_indexed=int(row["resources_indexed"]),
            chunks_indexed=int(row["chunks_indexed"]),
        )
