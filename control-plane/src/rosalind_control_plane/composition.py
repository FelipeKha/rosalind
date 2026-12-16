"""Composition root for mail-environment provisioning.

This is the only place that wires concrete adapters to the mail provisioning
ports. Temporal activities and tests call the same builder so they never
diverge.
"""

from __future__ import annotations

from pathlib import Path

from rosalind_control_plane.adapters.outbound.control_environments import (
    ControlEnvironmentResolver,
)
from rosalind_control_plane.adapters.outbound.control_mail_environments import (
    ControlMailEnvironmentRegistry,
)
from rosalind_control_plane.adapters.outbound.control_mail_relay import (
    ControlMailRelayCredentials,
)
from rosalind_control_plane.adapters.outbound.control_registry import (
    ControlEnvironmentRegistry,
)
from rosalind_control_plane.adapters.outbound.docker_runtime import (
    DockerRuntimeProvisioner,
)
from rosalind_control_plane.adapters.outbound.environment_catalog import (
    DirectoryEnvironmentCatalog,
)
from rosalind_control_plane.adapters.outbound.environment_migration import (
    EnvironmentMigrationExecutor,
)
from rosalind_control_plane.adapters.outbound.executor_applier import (
    ExecutorMigrationApplier,
)
from rosalind_control_plane.adapters.outbound.file_mail_pki import (
    FileMailCertificateAuthority,
)
from rosalind_control_plane.adapters.outbound.file_secrets import FileSecretStore
from rosalind_control_plane.adapters.outbound.mail_persistence import (
    PostgresS3MailPersistenceProvisioner,
)
from rosalind_control_plane.adapters.outbound.postgres_admin import (
    PostgresDatabaseAdmin,
)
from rosalind_control_plane.adapters.outbound.s3_admin import S3BucketAdmin
from rosalind_control_plane.adapters.outbound.service_credentials import (
    ServiceRoleCredentialProvisioner,
)
from rosalind_control_plane.adapters.outbound.stalwart_plan import (
    StalwartPlanRenderer,
)
from rosalind_control_plane.adapters.outbound.stalwart_source_credentials import (
    StalwartSourceCredentialProvisioner,
)
from rosalind_control_plane.application.services.mail_provisioning import (
    MailProvisioningService,
)
from rosalind_control_plane.application.services.provisioning import (
    ProvisioningService,
)
from rosalind_control_plane.config import Settings, settings
from rosalind_control_plane.domain.manifest import ManifestComponent

__all__ = [
    "build_data_environment_provisioner",
    "build_mail_provisioning_service",
    "build_service_role_provisioner",
]


def build_service_role_provisioner(
    config: Settings | None = None,
) -> ServiceRoleCredentialProvisioner:
    """Wire least-privilege per-service database roles for an environment."""
    config = config or settings
    admin = PostgresDatabaseAdmin(config.database_admin_url)
    registry = ControlEnvironmentRegistry(config.control_database_url)
    return ServiceRoleCredentialProvisioner(
        database_admin=admin,
        registry=registry,
        secrets=FileSecretStore(Path(config.secret_root)),
    )


def build_data_environment_provisioner(
    config: Settings | None = None,
) -> ProvisioningService:
    """Wire per-user data-environment provisioning for the account workflow."""
    config = config or settings
    admin = PostgresDatabaseAdmin(config.database_admin_url)
    registry = ControlEnvironmentRegistry(config.control_database_url)
    resolver = ControlEnvironmentResolver(
        control_database_url=config.control_database_url,
        admin_database_url=config.database_admin_url,
    )
    catalog = DirectoryEnvironmentCatalog(Path(config.catalog_root))
    executor = EnvironmentMigrationExecutor(
        resolver=resolver,
        catalog=catalog,
        lock_timeout_seconds=config.migration_lock_timeout_seconds,
    )
    components = (
        ManifestComponent(
            name="source",
            migration_environment="source",
            target_revision="0002_outbox_leases",
            depends_on=(),
        ),
        ManifestComponent(
            name="content",
            migration_environment="content",
            target_revision="0002_outbox_leases",
            depends_on=("source",),
        ),
        ManifestComponent(
            name="indexing",
            migration_environment="indexing",
            target_revision="0002_outbox_leases",
            depends_on=("content",),
        ),
    )
    applier = ExecutorMigrationApplier(
        executor=executor,
        release_id="dev-data-environment",
        components=components,
    )
    roles = build_service_role_provisioner(config)
    return ProvisioningService(
        database_admin=admin,
        registry=registry,
        applier=applier,
        database_prefix=config.environment_database_prefix,
        deployment_type="local",
        postgres_cluster_id="local",
        region=None,
        credentials_secret_ref="local-admin",
        service_roles=roles,
    )


def build_mail_provisioning_service(
    config: Settings | None = None,
) -> MailProvisioningService:
    config = config or settings
    secrets = FileSecretStore(Path(config.secret_root))
    runtime = DockerRuntimeProvisioner()
    buckets = S3BucketAdmin(
        endpoint_url=config.mail_s3_admin_endpoint,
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
        lmtp_port=config.mail_lmtp_port,
    )
    pki = FileMailCertificateAuthority(
        root=Path(config.mail_pki_root),
        valid_days=config.mail_certificate_valid_days,
        renew_before_days=config.mail_certificate_renew_before_days,
    )
    source_credentials = StalwartSourceCredentialProvisioner(
        runtime=runtime,
        registry=ControlEnvironmentRegistry(config.control_database_url),
        secrets=secrets,
        image=config.mail_probe_image,
        work_root=Path(config.mail_source_credential_work_root),
        allowed_ips=_allowed_ips(config.mail_source_allowed_ips),
    )
    return MailProvisioningService(
        registry=ControlMailEnvironmentRegistry(config.control_database_url),
        persistence=persistence,
        runtime=runtime,
        configurator=configurator,
        pki=pki,
        relay_credentials=ControlMailRelayCredentials(
            config.control_database_url, secrets=secrets
        ),
        image=config.mail_image,
        cli_image=config.mail_cli_image,
        container_prefix=config.mail_container_prefix,
        gateway_container=config.mail_gateway_container,
        edge_network=config.mail_edge_network,
        lmtp_port=config.mail_lmtp_port,
        egress_host=config.mail_egress_host,
        egress_port=config.mail_egress_port,
        ingress_certificate_name=config.mail_ingress_certificate_name,
        probe_image=config.mail_probe_image,
        memory_limit=config.mail_memory_limit,
        nano_cpus=config.mail_nano_cpus,
        readiness_timeout_seconds=config.mail_readiness_timeout_seconds,
        readiness_poll_seconds=config.mail_readiness_poll_seconds,
        oneshot_timeout_seconds=config.mail_oneshot_timeout_seconds,
        ca_bundle_path=config.mail_ca_bundle_path,
        source_credentials=source_credentials,
    )


def _allowed_ips(value: str) -> tuple[str, ...]:
    return tuple(part.strip() for part in value.split(",") if part.strip())
