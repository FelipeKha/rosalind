"""Opaque pagination cursors.

A cursor is bound to a request fingerprint so it cannot be replayed against a
different query or scope. It is not a security boundary: the environment and
source-account scope are always re-resolved server-side from the bearer token.
"""

from __future__ import annotations

import base64
import binascii
import json
import uuid
from dataclasses import dataclass
from datetime import datetime

from rosalind_retrieval.domain.search import AppError, InvalidSearchRequest

__all__ = ["Cursor", "CursorError", "decode", "encode"]

_CURSOR_VERSION = 1


class CursorError(AppError):
    """A cursor could not be decoded."""


@dataclass(frozen=True, slots=True)
class Cursor:
    kind: str  # "ranked" | "list"
    fingerprint: str
    offset: int = 0
    sent_at: datetime | None = None
    resource_id: uuid.UUID | None = None


def encode(cursor: Cursor) -> str:
    payload = {
        "v": _CURSOR_VERSION,
        "kind": cursor.kind,
        "fingerprint": cursor.fingerprint,
        "offset": cursor.offset,
        "sent_at": cursor.sent_at.isoformat() if cursor.sent_at else None,
        "resource_id": str(cursor.resource_id) if cursor.resource_id else None,
    }
    raw = json.dumps(payload, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode(token: str, *, fingerprint: str, kind: str) -> Cursor:
    try:
        padded = token + "=" * (-len(token) % 4)
        raw = base64.urlsafe_b64decode(padded.encode())
        payload = json.loads(raw)
    except (ValueError, binascii.Error, json.JSONDecodeError) as exc:
        raise CursorError("cursor is malformed") from exc
    if not isinstance(payload, dict):
        raise CursorError("cursor is malformed")
    if payload.get("v") != _CURSOR_VERSION:
        raise CursorError("cursor version is not supported")
    if payload.get("fingerprint") != fingerprint:
        raise InvalidSearchRequest(
            "cursor",
            "cursor does not match this request",
            "restart the search without a cursor",
        )
    if payload.get("kind") != kind:
        raise InvalidSearchRequest("cursor", "cursor does not match this search")
    sent_at: datetime | None = None
    if payload.get("sent_at") is not None:
        try:
            sent_at = datetime.fromisoformat(str(payload["sent_at"]))
        except ValueError as exc:
            raise CursorError("cursor timestamp is malformed") from exc
    resource_id: uuid.UUID | None = None
    if payload.get("resource_id") is not None:
        try:
            resource_id = uuid.UUID(str(payload["resource_id"]))
        except ValueError as exc:
            raise CursorError("cursor resource id is malformed") from exc
    offset = payload.get("offset", 0)
    if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
        raise CursorError("cursor offset is malformed")
    return Cursor(
        kind=kind,
        fingerprint=fingerprint,
        offset=offset,
        sent_at=sent_at,
        resource_id=resource_id,
    )
