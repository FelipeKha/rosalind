from __future__ import annotations

import uuid

from rosalind_database_management.domain import (
    DeploymentType,
    Environment,
    EnvironmentStatus,
    MigrationRunStatus,
    ReleaseStatus,
)


def test_enum_values() -> None:
    assert {item.value for item in DeploymentType} == {
        "rosalind",
        "user_controlled",
        "local",
    }
    assert "active" in {item.value for item in EnvironmentStatus}
    assert "succeeded" in {item.value for item in ReleaseStatus}
    assert "blocked" in {item.value for item in MigrationRunStatus}


def test_environment_value_object() -> None:
    environment = Environment(
        environment_id=uuid.uuid4(),
        user_id=None,
        deployment_type=DeploymentType.LOCAL,
        postgres_cluster_id="cluster-a",
        database_name="rosalind_env_abc",
        region=None,
        credentials_secret_ref="secret/env/abc",
        status=EnvironmentStatus.PROVISIONING,
    )
    assert environment.deployment_type is DeploymentType.LOCAL
