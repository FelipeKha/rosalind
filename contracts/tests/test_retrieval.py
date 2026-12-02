from __future__ import annotations

import uuid

import pytest

from rosalind_contracts import (
    EvidenceItem,
    RetrievalFilters,
    RetrievalRequest,
    RetrievalResponse,
    RetrievalWarning,
)
from rosalind_contracts.events import ContractError

REQUEST_ID = str(uuid.UUID("11111111-1111-1111-1111-111111111111"))
ENVIRONMENT_ID = str(uuid.UUID("22222222-2222-2222-2222-222222222222"))
RESOURCE_ID = str(uuid.UUID("33333333-3333-3333-3333-333333333333"))
CHUNK_ID = str(uuid.UUID("44444444-4444-4444-4444-444444444444"))
ACCOUNT_ID = str(uuid.UUID("55555555-5555-5555-5555-555555555555"))


def _evidence(**overrides: object) -> EvidenceItem:
    values: dict[str, object] = {
        "resource_id": RESOURCE_ID,
        "chunk_id": CHUNK_ID,
        "thread_id": "thread-1",
        "source_account_id": ACCOUNT_ID,
        "subject": "Invoice",
        "sender": "a@example.test",
        "recipients": ("b@example.test",),
        "sent_at": "2026-01-01T09:00:00+00:00",
        "matched_in": "body",
        "chunk_kind": "email_body",
        "seq": 0,
        "score": 0.75,
        "snippet": "…",
        "text": "The invoice number is 123.",
    }
    values.update(overrides)
    return EvidenceItem(**values)  # type: ignore[arg-type]


def _response() -> RetrievalResponse:
    return RetrievalResponse(
        request_id=REQUEST_ID,
        environment_id=ENVIRONMENT_ID,
        mode_effective="hybrid",
        results=(_evidence(),),
        applied_filters={"include_trash_spam": False},
        warnings=(
            RetrievalWarning(
                code="retrieval_degraded",
                message="semantic unavailable",
            ),
        ),
        next_cursor=None,
        total_estimate=None,
    )


def test_request_round_trip() -> None:
    request = RetrievalRequest(
        query="invoice number",
        keywords="invoice 123",
        mode="hybrid",
        sort="relevance",
        group_by="message",
        view="full",
        limit=10,
        max_context_tokens=6000,
        filters=RetrievalFilters(
            sender=("a@example.test",),
            recipient=("b@example.test",),
            has_attachment=True,
            include_trash_spam=True,
        ),
    )
    decoded = RetrievalRequest.from_dict(request.to_dict())
    assert decoded == request


def test_response_round_trip() -> None:
    response = _response()
    decoded = RetrievalResponse.from_dict(response.to_dict())
    assert decoded == response


def test_mode_is_validated() -> None:
    payload = RetrievalRequest(query="x").to_dict()
    payload["mode"] = "nonsense"
    with pytest.raises(ContractError):
        RetrievalRequest.from_dict(payload)


def test_missing_uuid_is_rejected() -> None:
    payload = _response().to_dict()
    payload["request_id"] = "not-a-uuid"
    with pytest.raises(ContractError):
        RetrievalResponse.from_dict(payload)


def test_missing_required_evidence_field_is_rejected() -> None:
    payload = _response().to_dict()
    payload["results"][0].pop("chunk_id")  # type: ignore[index]
    with pytest.raises(ContractError):
        RetrievalResponse.from_dict(payload)
