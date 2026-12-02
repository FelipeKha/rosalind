from __future__ import annotations

import hashlib
import uuid

from rosalind_contracts import (
    AttachmentRef,
    IndexableContentRef,
    IndexingSourceEmailRef,
    SourceParticipant,
)

from rosalind_indexing.chunking import build_attachment_chunks, build_email_chunks
from rosalind_indexing.domain.chunks import (
    ChunkingParams,
    ChunkKind,
    chunk_id,
    index_version,
)
from rosalind_indexing.domain.embedding import EmbeddingSpace, validate_vector

ACCOUNT = uuid.UUID("22222222-2222-2222-2222-222222222222")
RESOURCE = uuid.UUID("33333333-3333-3333-3333-333333333333")
CONTENT = uuid.UUID("55555555-5555-5555-5555-555555555555")
ATTACHMENT = uuid.UUID("44444444-4444-4444-4444-444444444444")
PROFILE = uuid.UUID("66666666-6666-6666-6666-666666666666")


class CharCounter:
    """One token per code point; deterministic and dependency-free."""

    @property
    def version(self) -> str:
        return "char/1"

    def count(self, text: str) -> int:
        return len(text)

    def split_boundaries(self, text: str, max_tokens: int) -> list[int]:
        if not text:
            return [0]
        bounds = list(range(0, len(text), max_tokens))
        if bounds[-1] != len(text):
            bounds.append(len(text))
        return bounds


def _params(**overrides: object) -> ChunkingParams:
    base = ChunkingParams(
        target_tokens=80,
        max_tokens=120,
        overlap_tokens=20,
        min_tail_tokens=10,
        max_chunks_per_attachment=5,
    )
    return ChunkingParams(**{**base.__dict__, **overrides})


def _email(**overrides: object) -> IndexingSourceEmailRef:
    base = dict(
        id=RESOURCE,
        source_account_id=ACCOUNT,
        source_email_id="e1",
        source_generation=3,
        source_status="active",
        subject="Quarterly plan",
        sent_at=None,
        received_at=None,
        has_attachment=False,
        participants=(
            SourceParticipant(
                role="from", name="Alex", address="alex@example.test", seq=0
            ),
            SourceParticipant(role="to", name=None, address="me@example.test", seq=0),
        ),
        keywords={},
    )
    base.update(overrides)
    return IndexingSourceEmailRef(**base)  # type: ignore[arg-type]


def _content(**overrides: object) -> IndexableContentRef:
    base = dict(
        id=CONTENT,
        resource_id=RESOURCE,
        source_generation=3,
        content_kind="email_body",
        attachment_id=None,
        extracted_content_hash="sha256:abc",
        normalised_text="",
        is_active=True,
    )
    base.update(overrides)
    return IndexableContentRef(**base)  # type: ignore[arg-type]


def test_short_email_is_one_prefixed_chunk() -> None:
    drafts = build_email_chunks(
        content=_content(normalised_text="Hello world"),
        email=_email(),
        counter=CharCounter(),
        params=_params(),
        version=index_version("char/1", _params()),
        chunking_profile_id=PROFILE,
    )
    assert len(drafts) == 1
    draft = drafts[0]
    assert draft.chunk_kind is ChunkKind.EMAIL_BODY
    assert draft.seq == 0
    assert draft.text == "Hello world"
    assert draft.text_for_index.startswith("Email |")
    assert "subject: Quarterly plan" in draft.text_for_index
    assert "from: Alex <alex@example.test>" in draft.text_for_index
    assert (
        draft.text_sha256
        == hashlib.sha256(draft.text_for_index.encode("utf-8")).hexdigest()
    )
    assert draft.sender_handle == "alex@example.test"
    assert draft.recipient_handles == ("me@example.test",)


def test_long_email_splits_deterministically() -> None:
    text = "\n\n".join(["word " * 40, "second " * 40, "third " * 40])
    params = _params()
    version = index_version("char/1", params)
    first = build_email_chunks(
        content=_content(normalised_text=text),
        email=_email(),
        counter=CharCounter(),
        params=params,
        version=version,
        chunking_profile_id=PROFILE,
    )
    second = build_email_chunks(
        content=_content(normalised_text=text),
        email=_email(),
        counter=CharCounter(),
        params=params,
        version=version,
        chunking_profile_id=PROFILE,
    )
    assert len(first) >= 2
    assert [d.id for d in first] == [d.id for d in second]
    assert [d.seq for d in first] == list(range(len(first)))
    assert all(d.token_count <= params.max_tokens for d in first)


def test_chunk_ids_include_content_and_profile() -> None:
    first = chunk_id(CONTENT, PROFILE, ChunkKind.EMAIL_BODY, 0)
    again = chunk_id(CONTENT, PROFILE, ChunkKind.EMAIL_BODY, 0)
    other_profile = chunk_id(CONTENT, uuid.uuid4(), ChunkKind.EMAIL_BODY, 0)
    assert first == again
    assert first != other_profile


def test_empty_body_is_header_only() -> None:
    drafts = build_email_chunks(
        content=_content(normalised_text=""),
        email=_email(),
        counter=CharCounter(),
        params=_params(),
        version="v1",
        chunking_profile_id=PROFILE,
    )
    assert len(drafts) == 1
    assert drafts[0].text == ""
    assert drafts[0].text_for_index.startswith("Email |")
    assert drafts[0].provenance["header_only"] is True


def test_attachment_prefix_and_cap() -> None:
    attachment = AttachmentRef(
        id=ATTACHMENT,
        resource_id=RESOURCE,
        source_generation=3,
        filename="report.pdf",
        detected_mime="application/pdf",
        page_count=2,
        truncated=False,
    )
    drafts = build_attachment_chunks(
        content=_content(
            content_kind="attachment_text",
            attachment_id=ATTACHMENT,
            normalised_text="page one\n\npage two\n\npage three",
        ),
        email=_email(has_attachment=True),
        attachment=attachment,
        counter=CharCounter(),
        params=_params(max_chunks_per_attachment=1),
        version="v1",
        chunking_profile_id=PROFILE,
    )
    assert len(drafts) == 1
    assert drafts[0].chunk_kind is ChunkKind.ATTACHMENT
    assert drafts[0].text_for_index.startswith("Attachment |")
    assert "file: report.pdf" in drafts[0].text_for_index
    assert drafts[0].attachment_id == ATTACHMENT
    assert drafts[0].provenance["filename"] == "report.pdf"


def test_validate_vector_rejects_bad_shape() -> None:
    space = EmbeddingSpace(
        name="test",
        model_id="m",
        revision="r",
        dtype="float16",
        dimension=3,
        normalized=True,
        column="emb",
    )
    validate_vector([1.0, 0.0, 0.0], space)
    try:
        validate_vector([1.0, 0.0], space)
    except ValueError:
        pass
    else:  # pragma: no cover - explicit failure
        raise AssertionError("expected dimension mismatch")
