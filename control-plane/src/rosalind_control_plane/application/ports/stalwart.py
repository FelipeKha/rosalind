"""Port for rendering and applying a Stalwart environment configuration.

The configurator owns the Stalwart-specific file formats (data-store config and
the provisioning plan). The application service treats it as an opaque step so
the mail runtime and the control plane stay free of Stalwart internals.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol

from rosalind_control_plane.application.ports.mail_persistence import (
    MailPersistence,
)

__all__ = [
    "StalwartConfigurator",
    "StalwartIdentity",
    "StalwartPlan",
]


@dataclass(frozen=True, slots=True)
class StalwartIdentity:
    """The identity/domain mapping a Stalwart environment is configured for."""

    domain: str
    username: str
    issuer_url: str
    audience: str
    claim_username: str = "preferred_username"


@dataclass(frozen=True, slots=True)
class StalwartPlan:
    config_path: str
    plan_path: str
    config_ref: str
    container_environment: Mapping[str, str]
    recovery_environment: Mapping[str, str]
    cli_environment: Mapping[str, str]


class StalwartConfigurator(Protocol):
    def render(
        self,
        *,
        environment_id: uuid.UUID,
        persistence: MailPersistence,
        identity: StalwartIdentity,
        recovery_endpoint: str,
    ) -> StalwartPlan:
        """Write the data-store config and provisioning plan for one environment."""
