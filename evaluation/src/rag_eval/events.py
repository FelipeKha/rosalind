"""Safe, structured progress and audit events for an evaluation run."""

from __future__ import annotations

import json
import re
import sys
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TextIO

_BEARER = re.compile(r"(?i)bearer\s+[A-Za-z0-9._~+/=-]+")


class EventLogger:
    """Writes JSONL audit events and a concise console timeline."""

    def __init__(
        self,
        path: Path,
        *,
        run_id: str,
        plan_id: str | None = None,
        quiet: bool = False,
        verbose: bool = False,
        console: TextIO | None = None,
    ) -> None:
        self.path = path
        self.run_id = run_id
        self.plan_id = plan_id
        self.quiet = quiet
        self.verbose = verbose
        self._console = console or sys.stderr
        self._secret_values: list[str] = []
        self._sequence = 0
        self._lock = threading.Lock()
        self._started = time.monotonic()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch(exist_ok=True)

    def register_secret(self, value: str | None) -> None:
        if value:
            self._secret_values.append(value)

    def _safe_text(self, value: str) -> str:
        for secret in sorted(self._secret_values, key=len, reverse=True):
            value = value.replace(secret, "[redacted]")
        return _BEARER.sub("Bearer [redacted]", value)

    def _safe(self, value: Any) -> Any:
        if isinstance(value, str):
            return self._safe_text(value)
        if isinstance(value, dict):
            return {str(key): self._safe(item) for key, item in value.items()}
        if isinstance(value, list):
            return [self._safe(item) for item in value]
        return value

    def emit(
        self,
        stage: str,
        event: str,
        *,
        outcome: str = "info",
        level: str = "info",
        account: str | None = None,
        message: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        with self._lock:
            self._sequence += 1
            payload: dict[str, Any] = {
                "seq": self._sequence,
                "timestamp": datetime.now(UTC).isoformat(),
                "run_id": self.run_id,
                "plan_id": self.plan_id,
                "stage": stage,
                "event": event,
                "level": level,
                "outcome": outcome,
                "elapsed_ms": round((time.monotonic() - self._started) * 1000, 3),
            }
            if account is not None:
                payload["account"] = account
            if message is not None:
                payload["message"] = message
            if details:
                payload["details"] = details
            payload = self._safe(payload)
            with self.path.open("a", encoding="utf-8") as handle:
                handle.write(
                    json.dumps(payload, ensure_ascii=False, sort_keys=True) + "\n"
                )
                handle.flush()
        self._console_event(stage, outcome, message, level, details)

    def _console_event(
        self,
        stage: str,
        outcome: str,
        message: str | None,
        level: str,
        details: dict[str, Any] | None,
    ) -> None:
        if self.quiet and outcome not in ("failed", "warning"):
            return
        if outcome in ("progress", "info") and not self.verbose and message is None:
            return
        text = self._safe_text(message or "")
        if not text and details:
            text = self._safe_text(", ".join(f"{k}={v}" for k, v in details.items()))
        line = f"[{stage}]"
        if text:
            line += f" {text}"
        else:
            line += f" {outcome}"
        print(line, file=self._console, flush=True)

    def redact(self, value: object) -> str:
        return self._safe_text(str(value))
