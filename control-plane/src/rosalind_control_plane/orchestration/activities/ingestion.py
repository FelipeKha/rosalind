"""Activities that prepare and trigger account email ingestion."""

from __future__ import annotations

import logging
import uuid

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
from rosalind_control_plane.adapters.outbound.s3_admin import S3BucketAdmin
from rosalind_control_plane.application.ports.stalwart import StalwartIdentity
from rosalind_control_plane.composition import (
    build_data_environment_provisioner,
    build_mail_provisioning_service,
)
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
            request.environment_id, request.account_id
        )
        is not None
    ):
        return EnsureSourceCredentialOutcome(
            mail_environment_id=environment.environment_id,
            status="existing",
        )

    identity_record = registry.mail_identity_for_account(request.account_id)
    if identity_record is None:
        raise RuntimeError("account mailbox identity is missing")
    mail_address, issuer = identity_record
    local_part, separator, domain = mail_address.strip().lower().partition("@")
    if not separator or domain != config.mail_domain:
        raise RuntimeError("account mail address does not match the mail domain")

    service = build_mail_provisioning_service(config)
    service.ensure_source_credentials(
        environment.environment_id,
        request.environment_id,
        StalwartIdentity(
            domain=domain,
            username=local_part,
            issuer_url=issuer,
            audience=config.mail_audience,
        ),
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
