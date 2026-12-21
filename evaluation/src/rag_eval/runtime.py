"""Shared-service preflight and explicit local stack startup."""

from __future__ import annotations

import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from rag_eval.events import EventLogger


class RuntimeUnavailable(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class RuntimeSettings:
    mode: str = "managed"
    repo_root: Path | None = None
    launch_recipe: str = "up"
    timeout_seconds: float = 600.0
    poll_seconds: float = 2.0
    keycloak_issuer: str | None = None


Probe = tuple[str, Callable[[], object]]


def _missing(probes: list[Probe]) -> list[str]:
    missing: list[str] = []
    for name, probe in probes:
        try:
            probe()
        except Exception:
            missing.append(name)
    return missing


def ensure_shared_services(
    settings: RuntimeSettings,
    probes: list[Probe],
    *,
    logger: EventLogger,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    logger.emit("runtime.preflight", "started", message="checking shared services")
    missing = _missing(probes)
    if not missing:
        logger.emit(
            "runtime.preflight",
            "succeeded",
            message="all shared services are ready",
        )
        return
    if settings.mode != "local":
        logger.emit(
            "runtime.preflight",
            "failed",
            outcome="failed",
            level="error",
            message=f"services unavailable: {', '.join(missing)}",
        )
        raise RuntimeUnavailable(
            "required services are unavailable in managed mode: " + ", ".join(missing)
        )
    if settings.repo_root is None:
        raise RuntimeUnavailable(
            "local startup is enabled but runtime.repo_root is not configured"
        )
    logger.emit(
        "runtime.launch",
        "started",
        message=f"starting local stack with `just {settings.launch_recipe}`",
    )
    started = time.monotonic()
    try:
        result = subprocess.run(
            ["just", settings.launch_recipe],
            cwd=settings.repo_root,
            capture_output=True,
            text=True,
            timeout=settings.timeout_seconds,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.emit(
            "runtime.launch",
            "failed",
            outcome="failed",
            level="error",
            message=f"local stack launch failed: {type(exc).__name__}",
        )
        raise RuntimeUnavailable("local stack launch failed") from exc
    if result.returncode != 0:
        tail = result.stderr.strip().splitlines()[-3:]
        safe_tail = logger.redact("\n".join(tail)) if tail else ""
        logger.emit(
            "runtime.launch",
            "failed",
            outcome="failed",
            level="error",
            message=f"local stack recipe exited {result.returncode}",
            details={"output_tail": safe_tail[:1000]} if safe_tail else None,
        )
        raise RuntimeUnavailable(
            f"`just {settings.launch_recipe}` exited {result.returncode}"
        )
    logger.emit(
        "runtime.launch",
        "succeeded",
        message=(
            f"local stack launcher exited after "
            f"{time.monotonic() - started:.1f}s; waiting for readiness"
        ),
    )

    deadline = time.monotonic() + settings.timeout_seconds
    while True:
        missing = _missing(probes)
        if not missing:
            logger.emit(
                "runtime.preflight",
                "succeeded",
                message="all shared services are ready",
            )
            return
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            logger.emit(
                "runtime.preflight",
                "failed",
                outcome="failed",
                level="error",
                message=f"services still unavailable: {', '.join(missing)}",
            )
            raise RuntimeUnavailable(
                "services did not become ready: " + ", ".join(missing)
            )
        sleep(min(settings.poll_seconds, remaining))
