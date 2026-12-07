from __future__ import annotations

import uuid
from typing import Any

from docker.errors import NotFound

from rosalind_control_plane.adapters.outbound.docker_runtime import (
    DockerRuntimeProvisioner,
)
from rosalind_control_plane.application.ports.mail_runtime import RuntimeSpec


class FakeContainer:
    def __init__(
        self,
        container_id: str,
        name: str,
        registry: dict[str, Any] | None = None,
        keys: tuple[str, ...] = (),
    ) -> None:
        self.id = container_id
        self.name = name
        self._registry = registry
        self._keys = keys
        self.status = "created"
        self.attrs: dict[str, Any] = {"State": {"Running": False, "Status": "created"}}
        self.started = False
        self.stopped = False
        self.removed = False

    def reload(self) -> None:
        pass

    def start(self) -> None:
        self.started = True
        self.status = "running"
        self.attrs = {"State": {"Running": True, "Status": "running"}}

    def stop(self, timeout: int = 30) -> None:
        self.stopped = True
        self.status = "exited"

    def remove(self, force: bool = False, v: bool = False) -> None:
        self.removed = True
        if self._registry is not None:
            for key in self._keys:
                self._registry.pop(key, None)


class FakeCollection:
    def __init__(self) -> None:
        self.items: dict[str, Any] = {}

    def get(self, name: str) -> Any:
        try:
            return self.items[name]
        except KeyError as exc:
            raise NotFound(f"{name} not found") from exc


class FakeNetwork:
    def __init__(self, name: str) -> None:
        self.name = name
        self.attrs: dict[str, Any] = {"Containers": {}}
        self.connected: list[str] = []
        self.disconnected: list[str] = []
        self.removed = False

    def connect(self, container: Any) -> None:
        self.connected.append(container.id)
        self.attrs["Containers"][container.id] = {}

    def disconnect(self, container: Any) -> None:
        self.disconnected.append(container.id)
        self.attrs["Containers"].pop(container.id, None)

    def remove(self, force: bool = False) -> None:
        self.removed = True


class FakeNetworks(FakeCollection):
    def create(self, name: str, **kwargs: Any) -> Any:
        network = FakeNetwork(name)
        self.items[name] = network
        return network


class FakeVolumes(FakeCollection):
    def create(self, name: str, **kwargs: Any) -> Any:
        volume = FakeObject(name)
        self.items[name] = volume
        return volume


class FakeContainers(FakeCollection):
    def create(self, **options: Any) -> FakeContainer:
        container_id = "cid-" + options["name"]
        container = FakeContainer(
            container_id,
            options["name"],
            registry=self.items,
            keys=(options["name"], container_id),
        )
        self.items[options["name"]] = container
        self.items[container_id] = container
        self.last_options = options
        return container


class FakeObject:
    def __init__(self, name: str) -> None:
        self.name = name
        self.removed = False

    def remove(self, force: bool = False) -> None:
        self.removed = True


class FakeImages:
    def __init__(self) -> None:
        self.pulled: list[str] = []

    def get(self, image: str) -> Any:
        raise NotFound(f"{image} not found")

    def pull(self, image: str) -> None:
        self.pulled.append(image)


class FakeClient:
    def __init__(self) -> None:
        self.networks = FakeNetworks()
        self.volumes = FakeVolumes()
        self.containers = FakeContainers()
        self.images = FakeImages()


def _spec() -> RuntimeSpec:
    return RuntimeSpec(
        environment_id=uuid.uuid4(),
        container_name="rosalind-mail-env",
        volume_name="rosalind-mail-env-data",
        network_name="rosalind-mail-env-net",
        image="stalwartlabs/stalwart:v1.2.2",
        config_path="/tmp/config.json",
        environment={"FOO": "bar"},
        labels={"rosalind.environment": "env"},
    )


def test_ensure_resources_is_idempotent() -> None:
    client = FakeClient()
    runtime = DockerRuntimeProvisioner(client)
    spec = _spec()

    runtime.ensure_network(spec.network_name)
    runtime.ensure_network(spec.network_name)
    runtime.ensure_volume(spec.volume_name)
    runtime.ensure_volume(spec.volume_name)
    first = runtime.ensure_container(spec)
    second = runtime.ensure_container(spec)

    assert len(client.networks.items) == 1
    assert len(client.volumes.items) == 1
    assert first == second
    assert first.private_endpoint == "http://rosalind-mail-env:8080"
    options = client.containers.last_options
    assert options["network"] == spec.network_name
    assert options["volumes"][spec.volume_name]["bind"] == "/var/lib/stalwart"
    assert options["volumes"][spec.config_path]["mode"] == "ro"
    assert options["labels"]["rosalind.managed"] == "true"


def test_lifecycle_and_status() -> None:
    client = FakeClient()
    runtime = DockerRuntimeProvisioner(client)
    spec = _spec()
    runtime.ensure_network(spec.network_name)
    runtime.ensure_volume(spec.volume_name)
    handle = runtime.ensure_container(spec)

    assert runtime.status(handle.runtime_ref).running is False
    runtime.start(handle.runtime_ref)
    assert runtime.status(handle.runtime_ref).running is True
    runtime.stop(handle.runtime_ref)
    runtime.remove(handle.runtime_ref)
    runtime.remove(handle.runtime_ref)
    assert runtime.status(handle.runtime_ref).running is False

    runtime.remove_network(spec.network_name)
    runtime.remove_volume(spec.volume_name)
    runtime.remove_network(spec.network_name)
    runtime.remove_volume(spec.volume_name)


def test_connect_network_is_idempotent() -> None:
    client = FakeClient()
    runtime = DockerRuntimeProvisioner(client)
    spec = _spec()
    runtime.ensure_network(spec.network_name)
    client.containers.create(image="gateway:test", name="gateway")

    runtime.connect_network("gateway", spec.network_name)
    runtime.connect_network("gateway", spec.network_name)

    network = client.networks.items[spec.network_name]
    assert network.connected == ["cid-gateway"]


def test_disconnect_network_is_idempotent() -> None:
    client = FakeClient()
    runtime = DockerRuntimeProvisioner(client)
    spec = _spec()
    runtime.ensure_network(spec.network_name)
    client.containers.create(image="gateway:test", name="gateway")
    runtime.connect_network("gateway", spec.network_name)

    runtime.disconnect_network("gateway", spec.network_name)
    runtime.disconnect_network("gateway", spec.network_name)

    network = client.networks.items[spec.network_name]
    assert network.disconnected == ["cid-gateway"]


def test_healthy_healthcheck_is_reported() -> None:
    client = FakeClient()
    runtime = DockerRuntimeProvisioner(client)
    spec = _spec()
    runtime.ensure_network(spec.network_name)
    runtime.ensure_volume(spec.volume_name)
    handle = runtime.ensure_container(spec)
    container = client.containers.items[handle.runtime_ref]
    container.attrs = {
        "State": {
            "Running": True,
            "Status": "running",
            "Health": {"Status": "healthy"},
        }
    }

    status = runtime.status(handle.runtime_ref)
    assert status.running is True
    assert status.healthy is True
    assert status.detail == "healthy"
