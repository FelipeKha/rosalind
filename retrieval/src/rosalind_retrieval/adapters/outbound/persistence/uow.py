"""Read-only SQL access to a user's ``source``/``indexing`` schemas.

Every query re-applies the server-resolved source-account scope and validates
resource lifecycle state. Cross-schema joins stay inside the user's own
database; no data leaves the environment boundary.
"""

from __future__ import annotations

import math
import uuid
from collections.abc import Sequence
from datetime import datetime
from typing import Protocol

from sqlalchemy import text
from sqlalchemy.orm import Session

from rosalind_retrieval.application.ports import (
    ActiveProfile,
    DataEnvironment,
    EvidenceMeta,
    ListResult,
    RetrievalHit,
)
from rosalind_retrieval.domain.email import EmailAttachment, EmailContent
from rosalind_retrieval.domain.search import ResolvedFilters, SortOrder

__all__ = ["SqlRetrievalUnitOfWork", "SqlUnitOfWorkFactory"]

_ACTIVE_PROFILE_SQL = text(
    "SELECT ap.chunking_profile_id, ap.embedding_profile_id, "
    "ep.model_name, ep.model_revision, ep.dimensions "
    "FROM indexing.active_profiles ap "
    "LEFT JOIN indexing.embedding_profiles ep "
    "ON ep.id = ap.embedding_profile_id "
    "WHERE ap.resource_type = 'email'"
)
_SOURCE_ACCOUNTS_SQL = text(
    "SELECT id FROM source.source_accounts WHERE connection_status = 'active'"
)
_RESOLVE_THREAD_SQL = text(
    "SELECT source_thread_id FROM source.emails "
    "WHERE id = :message_id "
    "AND source_account_id = ANY(CAST(:scope AS uuid[])) "
    "AND source_status IN ('active', 'trashed') "
    "AND deleted_at IS NULL"
)
_SELECT_EMAIL_SQL = text(
    "SELECT id, source_account_id, source_generation, source_thread_id, "
    "subject, sent_at, participants "
    "FROM source.emails "
    "WHERE id = :resource_id "
    "AND source_account_id = ANY(CAST(:scope AS uuid[])) "
    "AND source_status IN ('active', 'trashed') "
    "AND deleted_at IS NULL"
)
_SELECT_EMAIL_BODY_SQL = text(
    "SELECT normalised_text, raw_text "
    "FROM content.extracted_contents "
    "WHERE resource_id = :resource_id "
    "AND source_generation = :source_generation "
    "AND is_active = true "
    "AND content_kind = 'email_body' "
    "AND attachment_id IS NULL "
    "ORDER BY created_at DESC "
    "LIMIT 1"
)
_SELECT_ATTACHMENTS_SQL = text(
    "SELECT filename, detected_mime, size_bytes, extraction_status "
    "FROM content.attachments "
    "WHERE resource_id = :resource_id "
    "AND source_generation = :source_generation "
    "ORDER BY part_index"
)

_LEGACY_JOINS = (
    "JOIN source.emails e ON e.id = c.resource_id "
    "JOIN indexing.resource_index_state s ON s.resource_id = c.resource_id "
)

_EVIDENCE_COLUMNS = (
    "c.id AS chunk_id, c.resource_id, c.source_account_id, c.chunk_kind, c.seq, "
    "c.text, c.sender_handle, c.recipient_handles, "
    "c.sent_at AS chunk_sent_at, e.subject, e.source_thread_id, "
    "e.sent_at AS email_sent_at"
)


def _filter_clauses(
    filters: ResolvedFilters,
    source_account_ids: frozenset[uuid.UUID],
) -> tuple[list[str], dict[str, object]]:
    clauses = [
        "c.source_account_id = ANY(CAST(:scope_accounts AS uuid[]))",
        "e.source_status IN ('active', 'trashed')",
        "e.deleted_at IS NULL",
        "s.availability_status = 'active'",
        "s.current_generation = c.source_generation",
    ]
    params: dict[str, object] = {
        "scope_accounts": [str(item) for item in source_account_ids]
    }
    if filters.senders:
        clauses.append("c.sender_handle = ANY(CAST(:senders AS text[]))")
        params["senders"] = sorted(filters.senders)
    if filters.recipients:
        clauses.append("c.recipient_handles && CAST(:recipients AS text[])")
        params["recipients"] = sorted(filters.recipients)
    if filters.participants:
        clauses.append("c.participant_handles && CAST(:participants AS text[])")
        params["participants"] = sorted(filters.participants)
    if filters.date_from is not None:
        clauses.append("e.sent_at >= :date_from")
        params["date_from"] = filters.date_from
    if filters.date_before is not None:
        clauses.append("e.sent_at < :date_before")
        params["date_before"] = filters.date_before
    if filters.has_attachment is not None:
        clauses.append("c.has_attachment = :has_attachment")
        params["has_attachment"] = filters.has_attachment
    if filters.thread_id is not None:
        clauses.append("e.source_thread_id = :thread_id")
        params["thread_id"] = filters.thread_id
    if not filters.include_trash_spam:
        clauses.append("c.is_trash_or_spam = false")
    return clauses, params


def _vector_literal(vector: Sequence[float]) -> str:
    parts: list[str] = []
    for value in vector:
        number = float(value)
        if not math.isfinite(number):
            raise ValueError("query vector contains non-finite values")
        parts.append(f"{number:.8g}")
    return "[" + ",".join(parts) + "]"


def _uuid(value: object) -> uuid.UUID:
    if isinstance(value, uuid.UUID):
        return value
    return uuid.UUID(str(value))


def _text_tuple(value: object) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, (list, tuple)):
        return tuple(str(item) for item in value)
    return (str(value),)


def _datetime(value: object) -> datetime | None:
    return value if isinstance(value, datetime) else None


def _int(value: object) -> int:
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        return int(value)
    return int(str(value))


def _meta(row: dict[str, object]) -> EvidenceMeta:
    sent_at = _datetime(row.get("email_sent_at")) or _datetime(row.get("chunk_sent_at"))
    return EvidenceMeta(
        chunk_id=_uuid(row["chunk_id"]),
        resource_id=_uuid(row["resource_id"]),
        source_account_id=_uuid(row["source_account_id"]),
        thread_id=(
            str(row["source_thread_id"])
            if row.get("source_thread_id") is not None
            else None
        ),
        subject=(str(row["subject"]) if row.get("subject") is not None else None),
        sender=str(row.get("sender_handle") or ""),
        recipients=_text_tuple(row.get("recipient_handles")),
        sent_at=sent_at,
        chunk_kind=str(row.get("chunk_kind") or "email_body"),
        seq=_int(row.get("seq") or 0),
        text=str(row.get("text") or ""),
    )


def _participants(value: object) -> tuple[tuple[str, str], ...]:
    if not isinstance(value, (list, tuple)):
        return ()
    parsed: list[tuple[str, str]] = []
    for item in value:
        if not isinstance(item, dict):
            continue
        role = item.get("role")
        address = item.get("address")
        if isinstance(role, str) and isinstance(address, str) and address:
            parsed.append((role, address))
    return tuple(parsed)


def _sender(participants: tuple[tuple[str, str], ...]) -> str:
    for role, address in participants:
        if role in ("sender", "from"):
            return address
    return ""


def _recipients(participants: tuple[tuple[str, str], ...]) -> tuple[str, ...]:
    return tuple(
        address for role, address in participants if role in ("to", "cc", "bcc")
    )


class SqlRetrievalUnitOfWork:
    def __init__(self, session: Session) -> None:
        self._session = session
        # Fail closed: every query runs in a read-only transaction. The
        # statement timeout is configured on the engine connection.
        self._session.execute(text("SET TRANSACTION READ ONLY"))

    def __enter__(self) -> SqlRetrievalUnitOfWork:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def close(self) -> None:
        self._session.close()

    def source_account_ids(self) -> frozenset[uuid.UUID]:
        rows = self._session.execute(_SOURCE_ACCOUNTS_SQL).all()
        return frozenset(_uuid(row[0]) for row in rows)

    def active_profile(self) -> ActiveProfile | None:
        row = self._session.execute(_ACTIVE_PROFILE_SQL).mappings().first()
        if row is None:
            return None
        return ActiveProfile(
            chunking_profile_id=_uuid(row["chunking_profile_id"]),
            embedding_profile_id=_uuid(row["embedding_profile_id"]),
            model_name=(
                str(row["model_name"]) if row.get("model_name") is not None else None
            ),
            model_revision=(
                str(row["model_revision"])
                if row.get("model_revision") is not None
                else None
            ),
            dimensions=(
                int(row["dimensions"]) if row.get("dimensions") is not None else None
            ),
        )

    def resolve_thread(
        self, message_id: uuid.UUID, source_account_ids: frozenset[uuid.UUID]
    ) -> str | None:
        row = self._session.execute(
            _RESOLVE_THREAD_SQL,
            {
                "message_id": message_id,
                "scope": [str(item) for item in source_account_ids],
            },
        ).first()
        if row is None or row[0] is None:
            return None
        return str(row[0])

    def lexical(
        self,
        *,
        query: str,
        filters: ResolvedFilters,
        source_account_ids: frozenset[uuid.UUID],
        profile: ActiveProfile,
        limit: int,
    ) -> tuple[RetrievalHit, ...]:
        clauses, params = _filter_clauses(filters, source_account_ids)
        params.update(
            {
                "query": query,
                "chunking_profile_id": profile.chunking_profile_id,
                "limit": limit,
            }
        )
        sql = (
            "SELECT c.id AS chunk_id, c.resource_id, "
            "paradedb.score(c.id) AS score "
            "FROM indexing.chunks c "
            f"{_LEGACY_JOINS} "
            "WHERE c.text_for_index @@@ :query "
            "AND c.chunking_profile_id = :chunking_profile_id "
            f"AND {' AND '.join(clauses)} "
            "ORDER BY score DESC, c.id ASC "
            "LIMIT :limit"
        )
        rows = self._session.execute(text(sql), params).mappings().all()
        return tuple(
            RetrievalHit(
                chunk_id=_uuid(row["chunk_id"]),
                resource_id=_uuid(row["resource_id"]),
                rank=position,
                score=float(row["score"]),
            )
            for position, row in enumerate(rows, start=1)
        )

    def semantic(
        self,
        *,
        vector: list[float],
        dimensions: int,
        filters: ResolvedFilters,
        source_account_ids: frozenset[uuid.UUID],
        profile: ActiveProfile,
        limit: int,
    ) -> tuple[RetrievalHit, ...]:
        clauses, params = _filter_clauses(filters, source_account_ids)
        params.update(
            {
                "vector": _vector_literal(vector),
                "embedding_profile_id": profile.embedding_profile_id,
                "chunking_profile_id": profile.chunking_profile_id,
                "limit": limit,
            }
        )
        distance = f"(emb.vector <=> CAST(:vector AS halfvec({int(dimensions)})))"
        sql = (
            "SELECT emb.chunk_id AS chunk_id, c.resource_id, "
            f"{distance} AS distance "
            "FROM indexing.embeddings emb "
            "JOIN indexing.chunks c ON c.id = emb.chunk_id "
            f"{_LEGACY_JOINS} "
            "WHERE emb.embedding_profile_id = :embedding_profile_id "
            "AND c.chunking_profile_id = :chunking_profile_id "
            "AND emb.text_sha256 = c.text_sha256 "
            f"AND {' AND '.join(clauses)} "
            "ORDER BY distance ASC, emb.chunk_id ASC "
            "LIMIT :limit"
        )
        rows = self._session.execute(text(sql), params).mappings().all()
        hits: list[RetrievalHit] = []
        for position, row in enumerate(rows, start=1):
            d = float(row["distance"])
            hits.append(
                RetrievalHit(
                    chunk_id=_uuid(row["chunk_id"]),
                    resource_id=_uuid(row["resource_id"]),
                    rank=position,
                    score=1.0 - d,
                    distance=d,
                )
            )
        return tuple(hits)

    def list_messages(
        self,
        *,
        filters: ResolvedFilters,
        source_account_ids: frozenset[uuid.UUID],
        profile: ActiveProfile,
        sort: SortOrder,
        limit: int,
        keyset: tuple[datetime, uuid.UUID] | None,
    ) -> ListResult:
        clauses, params = _filter_clauses(filters, source_account_ids)
        params.update(
            {
                "chunking_profile_id": profile.chunking_profile_id,
                "limit": limit,
            }
        )
        base = (
            "FROM indexing.chunks c "
            f"{_LEGACY_JOINS} "
            "WHERE c.chunk_kind = 'email_body' AND c.seq = 0 "
            "AND c.chunking_profile_id = :chunking_profile_id "
            f"AND {' AND '.join(clauses)}"
        )
        total = int(
            self._session.execute(text(f"SELECT count(*) {base}"), params).scalar_one()
        )

        direction = "ASC" if sort is SortOrder.DATE_ASC else "DESC"
        keyset_sql = ""
        if keyset is not None:
            sent_at, resource_id = keyset
            params["ks_sent_at"] = sent_at
            params["ks_resource_id"] = resource_id
            comparator = ">" if direction == "ASC" else "<"
            keyset_sql = (
                " AND (e.sent_at "
                f"{comparator} :ks_sent_at OR "
                "(e.sent_at = :ks_sent_at AND c.resource_id "
                f"{comparator} :ks_resource_id))"
            )
        sql = (
            f"SELECT {_EVIDENCE_COLUMNS} "
            f"{base}{keyset_sql} "
            f"ORDER BY e.sent_at {direction} NULLS LAST, "
            f"c.resource_id {direction} "
            "LIMIT :limit"
        )
        rows = self._session.execute(text(sql), params).mappings().all()
        return ListResult(
            items=tuple(_meta(dict(row)) for row in rows),
            total=total,
        )

    def hydrate(
        self,
        *,
        chunk_ids: tuple[uuid.UUID, ...],
        source_account_ids: frozenset[uuid.UUID],
        include_trash_spam: bool,
    ) -> dict[uuid.UUID, EvidenceMeta]:
        if not chunk_ids:
            return {}
        clauses, params = _filter_clauses(
            ResolvedFilters(include_trash_spam=include_trash_spam),
            source_account_ids,
        )
        params["chunk_ids"] = [str(item) for item in chunk_ids]
        sql = (
            f"SELECT {_EVIDENCE_COLUMNS} "
            "FROM indexing.chunks c "
            f"{_LEGACY_JOINS} "
            "WHERE c.id = ANY(CAST(:chunk_ids AS uuid[])) "
            f"AND {' AND '.join(clauses)}"
        )
        rows = self._session.execute(text(sql), params).mappings().all()
        result: dict[uuid.UUID, EvidenceMeta] = {}
        for row in rows:
            meta = _meta(dict(row))
            result[meta.chunk_id] = meta
        return result

    def get_email(
        self,
        *,
        resource_id: uuid.UUID,
        source_account_ids: frozenset[uuid.UUID],
        max_chars: int,
    ) -> EmailContent | None:
        params = {
            "resource_id": resource_id,
            "scope": [str(item) for item in source_account_ids],
        }
        row = self._session.execute(_SELECT_EMAIL_SQL, params).mappings().first()
        if row is None:
            return None
        source_generation = _int(row["source_generation"])
        body_row = (
            self._session.execute(
                _SELECT_EMAIL_BODY_SQL,
                {
                    "resource_id": resource_id,
                    "source_generation": source_generation,
                },
            )
            .mappings()
            .first()
        )
        body_text = ""
        warnings: list[str] = []
        if body_row is not None:
            selected = body_row.get("normalised_text") or body_row.get("raw_text")
            if isinstance(selected, str):
                body_text = selected
        if not body_text:
            warnings.append("content_unavailable")
        truncated = len(body_text) > max_chars
        if truncated:
            body_text = body_text[:max_chars]

        attachment_rows = (
            self._session.execute(
                _SELECT_ATTACHMENTS_SQL,
                {
                    "resource_id": resource_id,
                    "source_generation": source_generation,
                },
            )
            .mappings()
            .all()
        )
        participants = _participants(row.get("participants"))
        return EmailContent(
            resource_id=_uuid(row["id"]),
            thread_id=(
                str(row["source_thread_id"])
                if row.get("source_thread_id") is not None
                else None
            ),
            source_account_id=_uuid(row["source_account_id"]),
            subject=(str(row["subject"]) if row.get("subject") is not None else None),
            sender=_sender(participants),
            recipients=_recipients(participants),
            sent_at=_datetime(row.get("sent_at")),
            body_text=body_text,
            truncated=truncated,
            attachments=tuple(
                EmailAttachment(
                    filename=(
                        str(item["filename"])
                        if item.get("filename") is not None
                        else None
                    ),
                    mime_type=(
                        str(item["detected_mime"])
                        if item.get("detected_mime") is not None
                        else None
                    ),
                    size_bytes=(
                        _int(item["size_bytes"])
                        if item.get("size_bytes") is not None
                        else None
                    ),
                    extraction_status=str(item.get("extraction_status") or ""),
                )
                for item in attachment_rows
            ),
            warnings=tuple(warnings),
        )


class _SessionProvider(Protocol):
    def session(self, environment: DataEnvironment) -> Session: ...


class SqlUnitOfWorkFactory:
    def __init__(self, sessions: _SessionProvider) -> None:
        self._sessions = sessions

    def __call__(self, environment: DataEnvironment) -> SqlRetrievalUnitOfWork:
        return SqlRetrievalUnitOfWork(self._sessions.session(environment))
