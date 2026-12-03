from __future__ import annotations

from rosalind_control_plane.adapters.outbound.http_readiness import (
    HttpReadinessProbe,
)


def test_unreachable_endpoint_is_not_ready() -> None:
    probe = HttpReadinessProbe(timeout=0.5)
    assert probe.is_ready("http://127.0.0.1:1") is False


def test_invalid_endpoint_is_not_ready() -> None:
    probe = HttpReadinessProbe(timeout=0.5)
    assert probe.is_ready("not-a-url") is False
