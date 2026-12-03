"""Composition root for mail-environment provisioning.

This is the only place that wires concrete adapters to the mail provisioning
ports. CLI commands and Temporal activities call the same builder so they never
diverge.
"""

from __future__ import annotations

from pathlib import Path

from rosalind_control_plane.adapters.outbound.control_mail_environments import (
    ControlMailEnvironmentRegistry,
)
from rosalind_control_plane.adapters.outbound.docker_runtime import (
    DockerRuntimeProvisioner,
)
from rosalind_control_plane.adapters.outbound.file_secrets import FileSecretStore
from rosalind_control_plane.adapters.outbound.http_readiness import (
    HttpReadinessProbe,
)
from rosalind_control_plane.adapters.outbound.mail_persistence import (
    PostgresS3MailPersistenceProvisioner,
)
from rosalind_control_plane.adapters.outbound.s3_admin import S3BucketAdmin
from rosalind_control_plane.adapters.outbound.stalwart_plan import (
    StalwartPlanRenderer,
)
from rosalind_control_plane.application.services.mail_provisioning import (
    MailProvisioningService,
)
from rosalind_control_plane.config import Settings, settings

__all__ = ["build_mail_provisioning_service"]


def build_mail_provisioning_service(
    config: Settings | None = None,
) -> MailProvisioningService:
    config = config or settings
    secrets = FileSecretStore(Path(config.secret_root))
    buckets = S3BucketAdmin(
        endpoint_url=config.mail_s3_endpoint,
        access_key=config.mail_s3_access_key,
        secret_key=config.mail_s3_secret_key,
        region=config.mail_s3_region,
    )
    persistence = PostgresS3MailPersistenceProvisioner(
        admin_database_url=config.mail_database_admin_url,
        postgres_cluster_id=config.mail_postgres_cluster_id,
        s3=buckets,
        secrets=secrets,
        s3_access_key=config.mail_s3_access_key,
        s3_secret_key=config.mail_s3_secret_key,
    )
    configurator = StalwartPlanRenderer(
        config_root=Path(config.mail_config_root),
        secrets=secrets,
        postgres_host=config.mail_postgres_host,
        postgres_port=config.mail_postgres_port,
        s3_endpoint_url=config.mail_s3_endpoint,
        s3_region=config.mail_s3_region,
    )
    return MailProvisioningService(
        registry=ControlMailEnvironmentRegistry(config.control_database_url),
        persistence=persistence,
        runtime=DockerRuntimeProvisioner(),
        readiness=HttpReadinessProbe(),
        configurator=configurator,
        image=config.mail_image,
        cli_image=config.mail_cli_image,
        container_prefix=config.mail_container_prefix,
        gateway_container=config.mail_gateway_container,
        memory_limit=config.mail_memory_limit,
        nano_cpus=config.mail_nano_cpus,
        readiness_timeout_seconds=config.mail_readiness_timeout_seconds,
        readiness_poll_seconds=config.mail_readiness_poll_seconds,
        oneshot_timeout_seconds=config.mail_oneshot_timeout_seconds,
    )
