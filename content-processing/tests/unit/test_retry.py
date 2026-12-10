from __future__ import annotations

import pytest
from rosalind_identity import EnvironmentNotOwnedError
from temporalio.exceptions import ApplicationError

from rosalind_content_processing.orchestration.retry import classify_activity_errors


def test_non_retryable_error_is_wrapped() -> None:
    @classify_activity_errors
    def activity() -> None:
        raise EnvironmentNotOwnedError("nope")

    with pytest.raises(ApplicationError) as captured:
        activity()
    assert captured.value.non_retryable is True


def test_transient_error_is_not_converted() -> None:
    @classify_activity_errors
    def activity() -> None:
        raise TimeoutError("temporary")

    with pytest.raises(TimeoutError):
        activity()
