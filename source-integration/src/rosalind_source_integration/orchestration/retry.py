"""Retry classification for source activities.

Transient network/database/object-storage failures keep Temporal's default
retry behaviour. Permanent conditions (missing/owned/suspended environment,
invalid credentials, missing checkpoint) are marked non-retryable so they fail
fast, surface an alert, and wait for an operator or credential rotation instead
of burning retries in a loop.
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

from rosalind_source_integration.adapters.outbound.environments import (
    EnvironmentNotActiveError,
    EnvironmentNotFoundError,
)
from rosalind_source_integration.adapters.outbound.jmap.errors import (
    JmapAuthError,
    JmapCapabilityError,
    JmapProtocolError,
)
from rosalind_source_integration.application.services.email_sync import (
    SyncStateMissing,
)

__all__ = ["NON_RETRYABLE_ERRORS", "classify_activity_errors"]

#: Failures that will not be fixed by retrying the same activity.
NON_RETRYABLE_ERRORS: tuple[type[BaseException], ...] = (
    SharedEnvironmentNotFound,
    SharedEnvironmentNotActive,
    EnvironmentNotOwnedError,
    EnvironmentNotFoundError,
    EnvironmentNotActiveError,
    JmapAuthError,
    JmapCapabilityError,
    JmapProtocolError,
    SyncStateMissing,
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
            except NON_RETRYABLE_ERRORS as exc:
                raise _to_application_error(exc) from exc

        return cast(F, async_wrapper)

    @functools.wraps(fn)
    def sync_wrapper(*args: Any, **kwargs: Any) -> Any:
        try:
            return fn(*args, **kwargs)
        except NON_RETRYABLE_ERRORS as exc:
            raise _to_application_error(exc) from exc

    return cast(F, sync_wrapper)
