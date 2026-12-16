"""Activities that prepare and trigger account email ingestion."""

from __future__ import annotations

import logging
import uuid
from pathlib import Path

from temporalio import activity
from temporalio.client import Client
from temporalio.common import WorkflowIDReusePolicy
from temporalio.exceptions import WorkflowAlreadyStartedError

from rosalind_control_plane.adapters.outbound.control_mail_environments import (
    ControlMailEnvironmentRegistry,
)
from rosalind_control_plane.adapters.outbound.control_registry import (
    ControlEnvironmentRegistry,
)
from rosalind_control_plane.adapters.outbound.docker_runtime import (
    DockerRuntimeProvisioner,
)
from rosalind_control_plane.adapters.outbound.file_secrets import FileSecretStore
from rosalind_control_plane.adapters.outbound.s3_admin import S3BucketAdmin
from rosalind_control_plane.adapters.outbound.stalwart_source_credentials import (
    StalwartSourceCredentialProvisioner,
)
from rosalind_control_plane.application.ports.source_credentials import (
    SourceCredentialProvisionSpec,
)
from rosalind_control_plane.composition import build_data_environment_provisioner
from rosalind_control_plane.config import Settings, settings
from rosalind_control_plane.domain.mail import MailEnvironmentStatus
from rosalind_control_plane.orchestration.contracts import (
    EnsureDataEnvironmentInput,
    EnsureDataEnvironmentOutcome,
    EnsureSourceCredentialInput,
    EnsureSourceCredentialOutcome,
    StartSourceSyncInput,
    StartSourceSyncOutcome,
)

__all__ = [
    "ensure_data_environment",
    "ensure_source_credential",
    "start_source_sync",
]

logger = logging.getLogger("rosalind.control_plane.activities.ingestion")


def _environment_database_name(config: Settings, account_id: uuid.UUID) -> str:
    return f"{config.environment_database_prefix}u_{account_id.hex}"


def _ensure_shared_bucket(config: Settings) -> None:
    admin = S3BucketAdmin(
        endpoint_url=config.environment_s3_endpoint,
        access_key=config.environment_s3_access_key,
        secret_key=config.environment_s3_secret_key,
        region=config.environment_s3_region,
    )
    admin.ensure_bucket(config.environment_s3_bucket)


@activity.defn
def ensure_data_environment(
    request: EnsureDataEnvironmentInput,
) -> EnsureDataEnvironmentOutcome:
    config = settings
    registry = ControlEnvironmentRegistry(config.control_database_url)
    existing = registry.find_active_for_account(request.account_id)
    _ensure_shared_bucket(config)
    if existing is not None:
        return EnsureDataEnvironmentOutcome(
            environment_id=existing[0],
            database_name=existing[1],
        )

    name = f"u_{request.account_id.hex}"
    service = build_data_environment_provisioner(config)
    environment_id = service.provision(name=name, user_id=request.account_id)
    resolved = registry.find_active_for_account(request.account_id)
    database_name = (
        resolved[1]
        if resolved is not None
        else _environment_database_name(config, request.account_id)
    )
    logger.info(
        "data_environment_ready",
        extra={
            "account_id": str(request.account_id),
            "environment_id": str(environment_id),
        },
    )
    return EnsureDataEnvironmentOutcome(
        environment_id=environment_id,
        database_name=database_name,
    )


@activity.defn
def ensure_source_credential(
    request: EnsureSourceCredentialInput,
) -> EnsureSourceCredentialOutcome:
    config = settings
    registry = ControlMailEnvironmentRegistry(config.control_database_url)
    environment = registry.find_live_for_account(request.account_id)
    if environment is None:
        raise RuntimeError("no live mail environment for account")
    if environment.status is not MailEnvironmentStatus.READY:
        raise RuntimeError(f"mail environment is {environment.status.value}, not ready")

    source_registry = ControlEnvironmentRegistry(config.control_database_url)
    if (
        source_registry.get_source_credential(
            environment.environment_id, request.account_id
        )
        is not None
    ):
        return EnsureSourceCredentialOutcome(
            mail_environment_id=environment.environment_id,
            status="existing",
        )

    local_part, separator, domain = request.mail_address.strip().lower().partition("@")
    if not separator or domain != config.mail_domain:
        raise RuntimeError("account mail address does not match the mail domain")

    secrets = FileSecretStore(Path(config.secret_root))
    admin_password = secrets.get(f"mail/{environment.environment_id}/stalwart-admin")
    adapter = StalwartSourceCredentialProvisioner(
        runtime=DockerRuntimeProvisioner(),
        registry=source_registry,
        secrets=secrets,
        image=config.mail_probe_image,
        work_root=Path(config.mail_source_credential_work_root),
        allowed_ips=tuple(
            part.strip()
            for part in config.mail_source_allowed_ips.split(",")
            if part.strip()
        ),
        timeout_seconds=config.mail_oneshot_timeout_seconds,
    )
    base = f"{config.mail_container_prefix}-{environment.environment_id.hex}"
    adapter.ensure(
        SourceCredentialProvisionSpec(
            environment_id=environment.environment_id,
            account_id=request.account_id,
            network_name=f"{base}-net",
            endpoint=f"http://{base}:8080",
            admin_username="admin",
            admin_password=admin_password,
            account_name=local_part,
            domain=domain,
        )
    )
    logger.info(
        "source_credential_ready",
        extra={
            "account_id": str(request.account_id),
            "mail_environment_id": str(environment.environment_id),
        },
    )
    return EnsureSourceCredentialOutcome(
        mail_environment_id=environment.environment_id,
        status="provisioned",
    )


@activity.defn
async def start_source_sync(request: StartSourceSyncInput) -> StartSourceSyncOutcome:
    config = settings
    client = await Client.connect(
        config.temporal_address,
        namespace=config.temporal_namespace,
    )
    workflow_id = f"source-account:{request.account_id}"
    payload = {
        "environment_id": str(request.environment_id),
        "account_id": str(request.account_id),
        "poll_seconds": request.poll_seconds,
    }
    try:
        await client.start_workflow(
            config.source_workflow_type,
            payload,
            id=workflow_id,
            task_queue=config.source_task_queue,
            id_reuse_policy=WorkflowIDReusePolicy.ALLOW_DUPLICATE_FAILED_ONLY,
        )
        return StartSourceSyncOutcome(status="started")
    except WorkflowAlreadyStartedError:
        handle = client.get_workflow_handle(workflow_id)
        await handle.signal("sync_now")
        return StartSourceSyncOutcome(status="triggered")
