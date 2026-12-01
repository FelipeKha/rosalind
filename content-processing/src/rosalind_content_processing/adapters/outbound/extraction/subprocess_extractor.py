"""Run attachment extraction in an isolated subprocess with resource limits."""

from __future__ import annotations

import json
import os
import resource
import subprocess  # nosec B404 - isolated parser for untrusted files
import sys
import tempfile

from rosalind_content_processing.domain.attachment import (
    AttachmentExtraction,
    AttachmentStatus,
)


class SubprocessAttachmentExtractor:
    def __init__(
        self,
        *,
        max_output_chars: int,
        timeout_seconds: float,
        max_bytes: int,
    ) -> None:
        self._max_output_chars = max_output_chars
        self._timeout_seconds = timeout_seconds
        self._max_bytes = max_bytes

    def extract(
        self,
        *,
        data: bytes,
        filename: str | None,
        declared_mime: str | None,
        detected_mime: str | None,
    ) -> AttachmentExtraction:
        if len(data) > self._max_bytes:
            return AttachmentExtraction(
                status=AttachmentStatus.REJECTED_LIMIT,
                error=f"size {len(data)} exceeds limit {self._max_bytes}",
            )
        fd, path = tempfile.mkstemp()
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
            return self._run(path, filename, declared_mime, detected_mime)
        finally:
            try:
                os.remove(path)
            except OSError:
                pass

    def _run(
        self,
        path: str,
        filename: str | None,
        declared_mime: str | None,
        detected_mime: str | None,
    ) -> AttachmentExtraction:
        command = [
            sys.executable,
            "-m",
            "rosalind_content_processing.adapters.outbound.extraction.attachment_worker",
            path,
            filename or "-",
            declared_mime or "-",
            detected_mime or "-",
            str(self._max_output_chars),
        ]

        def _limits() -> None:
            limit = self._max_bytes + (512 << 20)
            try:
                resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
            except ValueError, OSError:
                pass

        try:
            completed = subprocess.run(  # nosec B603 - fixed argv, blob via temp file
                command,
                capture_output=True,
                timeout=self._timeout_seconds,
                preexec_fn=_limits,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return AttachmentExtraction(
                status=AttachmentStatus.FAILED, error="extraction timed out"
            )
        except OSError as exc:
            return AttachmentExtraction(
                status=AttachmentStatus.FAILED, error=f"worker unavailable: {exc}"
            )

        if completed.returncode != 0:
            return AttachmentExtraction(
                status=AttachmentStatus.FAILED,
                error=completed.stderr.decode("utf-8", errors="replace").strip()
                or f"worker exited {completed.returncode}",
            )
        try:
            payload = json.loads(completed.stdout.decode("utf-8"))
            return AttachmentExtraction(
                status=AttachmentStatus(payload["status"]),
                text=payload["text"],
                method=payload["method"],
                page_count=payload["page_count"],
                error=payload["error"],
                truncated=payload["truncated"],
            )
        except (ValueError, KeyError, TypeError) as exc:
            return AttachmentExtraction(
                status=AttachmentStatus.FAILED, error=f"bad worker output: {exc}"
            )
