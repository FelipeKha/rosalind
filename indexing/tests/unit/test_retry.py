from __future__ import annotations

import pytest
from rosalind_identity import EnvironmentNotOwnedError
from temporalio.exceptions import ApplicationError

from rosalind_indexing.application.ports.embedding import (
    EmbeddingError,
    TransientEmbeddingError,
)
from rosalind_indexing.orchestration.retry import classify_activity_errors


def test_environment_error_is_non_retryable() -> None:
    @classify_activity_errors
    def activity() -> None:
        raise EnvironmentNotOwnedError("nope")

    with pytest.raises(ApplicationError) as captured:
        activity()
    assert captured.value.non_retryable is True


def test_permanent_embedding_error_is_non_retryable() -> None:
    @classify_activity_errors
    def activity() -> None:
        raise EmbeddingError("bad input")

    with pytest.raises(ApplicationError) as captured:
        activity()
    assert captured.value.non_retryable is True


def test_transient_embedding_error_is_retryable() -> None:
    @classify_activity_errors
    def activity() -> None:
        raise TransientEmbeddingError("timeout")

    with pytest.raises(TransientEmbeddingError):
        activity()
