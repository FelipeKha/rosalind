"""Versioned processing-profile identity.

A profile identifies the exact transformation configuration used to produce an
extraction. Its fingerprint is a stable hash over the versions and limits, so
changing any of them produces a new profile and new derived rows.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ProcessingProfileSpec:
    fingerprint: str
    parser_name: str
    parser_version: str
    html_normaliser_version: str
    body_selection_version: str
    attachment_extractor_versions: Mapping[str, str]
    limits: Mapping[str, object]


def build_profile_spec(
    *,
    parser_name: str,
    parser_version: str,
    html_normaliser_version: str,
    body_selection_version: str,
    attachment_extractor_versions: Mapping[str, str],
    limits: Mapping[str, object],
) -> ProcessingProfileSpec:
    payload = {
        "parser_name": parser_name,
        "parser_version": parser_version,
        "html_normaliser_version": html_normaliser_version,
        "body_selection_version": body_selection_version,
        "attachment_extractor_versions": dict(attachment_extractor_versions),
        "limits": dict(limits),
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    fingerprint = "sha256:" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return ProcessingProfileSpec(
        fingerprint=fingerprint,
        parser_name=parser_name,
        parser_version=parser_version,
        html_normaliser_version=html_normaliser_version,
        body_selection_version=body_selection_version,
        attachment_extractor_versions=dict(attachment_extractor_versions),
        limits=dict(limits),
    )
