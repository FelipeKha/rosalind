"""Retry classification for indexing activities.

Transient embedding/model-serving failures retry with Temporal's default
behaviour. Permanent conditions (missing/owned/suspended environment, a
non-transient embedder failure) fail fast instead of looping.
"""

from __future__ import annotations

import functools
import inspect
from collections.abc import Callable
from typing import Any, cast

from rosalind_identity import (
    EnvironmentNotActiveError as SharedEnvironmentNotActive,
)
from rosalind_identity import (
    EnvironmentNotFoundError as SharedEnvironmentNotFound,
)
from rosalind_identity import EnvironmentNotOwnedError
from temporalio.exceptions import ApplicationError

from rosalind_indexing.adapters.outbound.environments import (
    EnvironmentNotActiveError,
    EnvironmentNotFoundError,
)
from rosalind_indexing.application.ports.embedding import (
    EmbeddingError,
    TransientEmbeddingError,
)

__all__ = ["classify_activity_errors"]

_NON_RETRYABLE: tuple[type[BaseException], ...] = (
    SharedEnvironmentNotFound,
    SharedEnvironmentNotActive,
    EnvironmentNotOwnedError,
    EnvironmentNotFoundError,
    EnvironmentNotActiveError,
)


def _is_non_retryable(exc: BaseException) -> bool:
    if isinstance(exc, ApplicationError):
        return False
    if isinstance(exc, _NON_RETRYABLE):
        return True
    return isinstance(exc, EmbeddingError) and not isinstance(
        exc, TransientEmbeddingError
    )


def _to_application_error(exc: BaseException) -> ApplicationError:
    message = str(exc)[:500] or type(exc).__name__
    return ApplicationError(message, type=type(exc).__name__, non_retryable=True)


def classify_activity_errors[F: Callable[..., Any]](fn: F) -> F:
    """Re-raise known permanent failures as non-retryable Temporal errors."""
    if inspect.iscoroutinefunction(fn):

        @functools.wraps(fn)
        async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
            try:
                return await fn(*args, **kwargs)
            except Exception as exc:
                if _is_non_retryable(exc):
                    raise _to_application_error(exc) from exc
                raise

        return cast(F, async_wrapper)

    @functools.wraps(fn)
    def sync_wrapper(*args: Any, **kwargs: Any) -> Any:
        try:
            return fn(*args, **kwargs)
        except Exception as exc:
            if _is_non_retryable(exc):
                raise _to_application_error(exc) from exc
            raise

    return cast(F, sync_wrapper)
