"""Stalwart/JMAP source connector adapter."""

from rosalind_source_integration.adapters.outbound.jmap.client import JmapClient
from rosalind_source_integration.adapters.outbound.jmap.errors import (
    JmapAuthError,
    JmapCapabilityError,
    JmapConnectionError,
    JmapError,
    JmapMethodError,
    JmapProtocolError,
)

__all__ = [
    "JmapAuthError",
    "JmapCapabilityError",
    "JmapClient",
    "JmapConnectionError",
    "JmapError",
    "JmapMethodError",
    "JmapProtocolError",
]
