"""Ports for the mail runtime (one Stalwart pod per environment).

The runtime is the only layer that knows about Docker. Domain and application
code deal in environment ids, stable names and private endpoints so a later
runtime (for example Kubernetes) can be added behind the same contract.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Protocol

__all__ = [
    "OneShotSpec",
    "RuntimeHandle",
    "RuntimeProvisioner",
    "RuntimeSpec",
    "RuntimeStatus",
]


@dataclass(frozen=True, slots=True)
class RuntimeSpec:
    environment_id: uuid.UUID
    container_name: str
    volume_name: str
    network_name: str
    image: str
    config_path: str
    environment: Mapping[str, str] = field(default_factory=dict)
    labels: Mapping[str, str] = field(default_factory=dict)
    mounts: Mapping[str, Mapping[str, str]] = field(default_factory=dict)
    memory_limit: str | None = None
    nano_cpus: int | None = None
    data_mount_path: str = "/var/lib/stalwart"
    config_mount_path: str = "/etc/stalwart/config.json"


@dataclass(frozen=True, slots=True)
class RuntimeHandle:
    runtime_ref: str
    private_endpoint: str


@dataclass(frozen=True, slots=True)
class RuntimeStatus:
    running: bool
    healthy: bool
    detail: str | None = None


@dataclass(frozen=True, slots=True)
class OneShotSpec:
    """A short-lived container (for example the Stalwart provisioning CLI)."""

    image: str
    command: tuple[str, ...]
    environment: Mapping[str, str]
    network_name: str
    mounts: Mapping[str, Mapping[str, str]] = field(default_factory=dict)
    name: str = ""
    labels: Mapping[str, str] = field(default_factory=dict)
    timeout_seconds: float = 120.0


class RuntimeProvisioner(Protocol):
    def ensure_network(self, network_name: str) -> None:
        """Create the environment's private network if absent."""

    def connect_network(self, container_ref: str, network_name: str) -> None:
        """Attach an existing container (the gateway) to an environment network."""

    def disconnect_network(self, container_ref: str, network_name: str) -> None:
        """Detach an existing container from an environment network."""

    def ensure_volume(self, volume_name: str) -> None:
        """Create the environment's data volume if absent."""

    def ensure_container(self, spec: RuntimeSpec) -> RuntimeHandle:
        """Create the container if absent; never starts it."""

    def start(self, runtime_ref: str) -> None:
        """Start a created container."""

    def stop(self, runtime_ref: str) -> None:
        """Stop a running container without removing it."""

    def remove(self, runtime_ref: str) -> None:
        """Remove the container; the data volume is always preserved."""

    def remove_network(self, network_name: str) -> None:
        """Remove the environment's private network."""

    def remove_volume(self, volume_name: str) -> None:
        """Remove the environment's data volume (retention must be applied)."""

    def status(self, runtime_ref: str) -> RuntimeStatus:
        """Return the container's running/health state."""

    def run_oneshot(self, spec: OneShotSpec) -> int:
        """Run a container to completion and return its exit code."""
