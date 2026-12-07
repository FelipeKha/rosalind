"""Docker-backed runtime for per-user Stalwart environments.

This is the only module allowed to talk to the Docker Engine. It is confined to
the provisioner; the gateway and application services never see Docker types.
All resources are named deterministically and labelled so reconciliation can
find them without storing ephemeral container IPs.
"""

from __future__ import annotations

from typing import Any

import docker
from docker.errors import APIError, NotFound

from rosalind_control_plane.application.ports.mail_runtime import (
    OneShotSpec,
    RuntimeHandle,
    RuntimeSpec,
    RuntimeStatus,
)

__all__ = ["DockerRuntimeProvisioner"]

_MANAGED_LABEL = "rosalind.managed"
_PRIVATE_PORT = 8080


class DockerRuntimeProvisioner:
    def __init__(
        self, client: Any | None = None, *, private_port: int = _PRIVATE_PORT
    ) -> None:
        self._client: Any = client or docker.from_env()
        self._private_port = private_port

    def ensure_network(self, network_name: str) -> None:
        try:
            self._client.networks.get(network_name)
        except NotFound:
            self._client.networks.create(
                network_name,
                driver="bridge",
                labels={_MANAGED_LABEL: "true"},
            )

    def ensure_volume(self, volume_name: str) -> None:
        try:
            self._client.volumes.get(volume_name)
        except NotFound:
            self._client.volumes.create(
                name=volume_name, labels={_MANAGED_LABEL: "true"}
            )

    def connect_network(self, container_ref: str, network_name: str) -> None:
        network = self._client.networks.get(network_name)
        container = self._get(container_ref)
        if container is None:
            raise NotFound(f"container {container_ref} not found")
        attached = (network.attrs or {}).get("Containers") or {}
        if container.id in attached:
            return
        try:
            network.connect(container)
        except APIError as exc:
            if "already exists" in str(exc).lower():
                return
            raise

    def disconnect_network(self, container_ref: str, network_name: str) -> None:
        try:
            network = self._client.networks.get(network_name)
        except NotFound:
            return
        container = self._get(container_ref)
        if container is None:
            return
        attached = (network.attrs or {}).get("Containers") or {}
        if container.id not in attached:
            return
        network.disconnect(container)

    def ensure_container(self, spec: RuntimeSpec) -> RuntimeHandle:
        try:
            container = self._client.containers.get(spec.container_name)
        except NotFound:
            self._ensure_image(spec.image)
            volumes = {
                spec.volume_name: {
                    "bind": spec.data_mount_path,
                    "mode": "rw",
                },
                spec.config_path: {
                    "bind": spec.config_mount_path,
                    "mode": "ro",
                },
                **{host: dict(config) for host, config in spec.mounts.items()},
            }
            options: dict[str, Any] = {
                "image": spec.image,
                "name": spec.container_name,
                "detach": True,
                "environment": dict(spec.environment),
                "labels": {_MANAGED_LABEL: "true", **dict(spec.labels)},
                "volumes": volumes,
                "network": spec.network_name,
                "restart_policy": {"Name": "unless-stopped"},
                "extra_hosts": {
                    "host.docker.internal": "host-gateway",
                    "auth.rosalind.test": "host-gateway",
                },
            }
            if spec.memory_limit is not None:
                options["mem_limit"] = spec.memory_limit
            if spec.nano_cpus is not None:
                options["nano_cpus"] = spec.nano_cpus
            container = self._client.containers.create(**options)
        return RuntimeHandle(
            runtime_ref=str(container.id),
            private_endpoint=f"http://{spec.container_name}:{self._private_port}",
        )

    def start(self, runtime_ref: str) -> None:
        container = self._get(runtime_ref)
        if container is not None:
            container.reload()
            if container.status != "running":
                container.start()

    def stop(self, runtime_ref: str) -> None:
        container = self._get(runtime_ref)
        if container is not None:
            container.reload()
            if container.status == "running":
                container.stop(timeout=30)

    def remove(self, runtime_ref: str) -> None:
        container = self._get(runtime_ref)
        if container is not None:
            container.remove(force=True, v=False)

    def remove_network(self, network_name: str) -> None:
        try:
            self._client.networks.get(network_name).remove()
        except NotFound:
            return

    def remove_volume(self, volume_name: str) -> None:
        try:
            self._client.volumes.get(volume_name).remove(force=True)
        except NotFound:
            return

    def status(self, runtime_ref: str) -> RuntimeStatus:
        container = self._get(runtime_ref)
        if container is None:
            return RuntimeStatus(running=False, healthy=False, detail="missing")
        container.reload()
        state = container.attrs.get("State", {})
        running = bool(state.get("Running", False))
        health = state.get("Health", {})
        health_status = health.get("Status") if isinstance(health, dict) else None
        healthy = health_status == "healthy" if health_status else running
        return RuntimeStatus(
            running=running,
            healthy=healthy,
            detail=health_status or state.get("Status"),
        )

    def run_oneshot(self, spec: OneShotSpec) -> int:
        self._ensure_image(spec.image)
        if spec.name:
            try:
                self._client.containers.get(spec.name).remove(force=True)
            except NotFound:
                pass
        container = self._client.containers.run(
            image=spec.image,
            command=list(spec.command),
            environment=dict(spec.environment),
            network=spec.network_name,
            volumes={host: dict(config) for host, config in spec.mounts.items()},
            name=spec.name or None,
            labels={_MANAGED_LABEL: "true", **dict(spec.labels)},
            detach=True,
        )
        try:
            result = container.wait(timeout=spec.timeout_seconds)
        finally:
            container.remove(force=True)
        return int(result.get("StatusCode", 1))

    def _get(self, runtime_ref: str) -> Any | None:
        try:
            return self._client.containers.get(runtime_ref)
        except NotFound:
            return None

    def _ensure_image(self, image: str) -> None:
        try:
            self._client.images.get(image)
        except NotFound:
            self._client.images.pull(image)
