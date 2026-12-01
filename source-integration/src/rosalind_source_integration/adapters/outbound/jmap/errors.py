"""JMAP adapter errors.

These are provider-facing errors; they stop at the adapter boundary and are
mapped to retry decisions or operational metrics by the application layer.
"""

from __future__ import annotations


class JmapError(Exception):
    """Base class for JMAP adapter failures."""


class JmapConnectionError(JmapError):
    """Transport failure or a transient server error."""

    def __init__(self, message: str, *, retryable: bool = True):
        super().__init__(message)
        self.retryable = retryable


class JmapAuthError(JmapError):
    """Authentication or authorization failure (do not retry blindly)."""


class JmapProtocolError(JmapError):
    """Malformed request/response or an unexpected protocol state."""


class JmapCapabilityError(JmapError):
    """The server does not expose the capabilities the connector requires."""


class JmapMethodError(JmapError):
    """A JMAP method returned an ``error`` response."""

    def __init__(self, error_type: str, description: str | None = None):
        message = f"JMAP method error: {error_type}"
        if description:
            message = f"{message} ({description})"
        super().__init__(message)
        self.error_type = error_type
        self.description = description
        self.retryable = error_type in {
            "serverUnavailable",
            "serverFail",
            "serverPartialFail",
            "tooManyRequests",
        }
