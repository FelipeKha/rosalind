"""Privacy-safe operational metrics.

Metrics carry counts, durations and bounded error categories only. They never
carry account ids, environment ids, email addresses, subjects, message ids, or
any content. The default is a no-op so tests and local runs need no metrics
server; production enables a namespaced Prometheus registry and HTTP exposition.
"""

from __future__ import annotations

from typing import Protocol

__all__ = [
    "Metrics",
    "NullMetrics",
    "PrometheusMetrics",
    "configure_metrics",
    "get_metrics",
]

#: Bounded quarantine reason codes. Keep this set small.
_QUARANTINE_REASONS = frozenset({"invalid_event", "max_attempts"})


class Metrics(Protocol):
    def outbox_claimed(self, count: int) -> None: ...

    def outbox_published(self, count: int) -> None: ...

    def outbox_failed(self, count: int) -> None: ...

    def outbox_quarantined(self, reason: str) -> None: ...


class NullMetrics:
    def outbox_claimed(self, count: int) -> None:
        return None

    def outbox_published(self, count: int) -> None:
        return None

    def outbox_failed(self, count: int) -> None:
        return None

    def outbox_quarantined(self, reason: str) -> None:
        return None


class PrometheusMetrics:
    def __init__(self, namespace: str = "rosalind_source_integration") -> None:
        from prometheus_client import Counter

        self._claimed = Counter(
            f"{namespace}_outbox_claimed_total",
            "Outbox events claimed for dispatch.",
        )
        self._published = Counter(
            f"{namespace}_outbox_published_total",
            "Outbox events dispatched successfully.",
        )
        self._failed = Counter(
            f"{namespace}_outbox_failed_total",
            "Outbox dispatch attempts that will be retried.",
        )
        self._quarantined = Counter(
            f"{namespace}_outbox_quarantined_total",
            "Outbox events made terminal without dispatch.",
            ["reason"],
        )

    def outbox_claimed(self, count: int) -> None:
        if count:
            self._claimed.inc(count)

    def outbox_published(self, count: int) -> None:
        if count:
            self._published.inc(count)

    def outbox_failed(self, count: int) -> None:
        if count:
            self._failed.inc(count)

    def outbox_quarantined(self, reason: str) -> None:
        label = reason if reason in _QUARANTINE_REASONS else "other"
        self._quarantined.labels(reason=label).inc()


_metrics: Metrics = NullMetrics()


def configure_metrics(
    *,
    enabled: bool,
    port: int | None = None,
    namespace: str = "rosalind_source_integration",
) -> Metrics:
    """Select the process metrics implementation, optionally serving /metrics."""
    global _metrics
    if not enabled:
        _metrics = NullMetrics()
        return _metrics
    _metrics = PrometheusMetrics(namespace)
    if port is not None:
        from prometheus_client import start_http_server

        start_http_server(port)
    return _metrics


def get_metrics() -> Metrics:
    return _metrics
