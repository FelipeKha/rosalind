"""Temporal activities for mail-environment lifecycle.

Activities are synchronous so blocking Docker/Postgres/S3 work runs in the
worker's thread pool. Known provisioning failures are returned as failed
outcomes; unexpected errors propagate so Temporal can retry.
"""

from __future__ import annotations

import logging

from temporalio import activity

from rosalind_control_plane.application.ports.stalwart import StalwartIdentity
from rosalind_control_plane.application.services.mail_provisioning import (
    MailProvisioningError,
    MailProvisioningRequest,
)
from rosalind_control_plane.composition import build_mail_provisioning_service
from rosalind_control_plane.orchestration.contracts import (
    MailEnvironmentOutcome,
    MailLifecycleInput,
    MailProvisionInput,
)

__all__ = [
    "delete_mail_environment",
    "provision_mail_environment",
    "reconnect_ready_mail_routes",
    "resume_mail_environment",
    "suspend_mail_environment",
]

logger = logging.getLogger("rosalind.control_plane.activities.mail")


@activity.defn
def reconnect_ready_mail_routes() -> int:
    """Reattach the shared gateway to every ready environment network."""
    service = build_mail_provisioning_service()
    count = service.reconnect_ready_routes()
    logger.info("mail_routes_reconnected", extra={"count": count})
    return count


@activity.defn
def provision_mail_environment(
    request: MailProvisionInput,
) -> MailEnvironmentOutcome:
    service = build_mail_provisioning_service()
    try:
        environment = service.provision(
            MailProvisioningRequest(
                account_id=request.account_id,
                operation_id=request.operation_id,
                identity=StalwartIdentity(
                    domain=request.domain,
                    username=request.username,
                    issuer_url=request.issuer_url,
                    audience=request.audience,
                    claim_username=request.claim_username,
                ),
            )
        )
    except MailProvisioningError as exc:
        return MailEnvironmentOutcome(
            environment_id=None,
            status="failed",
            error_code=type(exc).__name__,
            error_message=str(exc)[:500],
        )
    return MailEnvironmentOutcome(
        environment_id=environment.environment_id,
        status=environment.status.value,
    )


@activity.defn
def suspend_mail_environment(
    request: MailLifecycleInput,
) -> MailEnvironmentOutcome:
    service = build_mail_provisioning_service()
    try:
        environment = service.suspend(request.environment_id)
    except MailProvisioningError as exc:
        return MailEnvironmentOutcome(
            environment_id=request.environment_id,
            status="failed",
            error_code=type(exc).__name__,
            error_message=str(exc)[:500],
        )
    return MailEnvironmentOutcome(
        environment_id=environment.environment_id,
        status=environment.status.value,
    )


@activity.defn
def resume_mail_environment(
    request: MailLifecycleInput,
) -> MailEnvironmentOutcome:
    service = build_mail_provisioning_service()
    try:
        environment = service.resume(request.environment_id)
    except MailProvisioningError as exc:
        return MailEnvironmentOutcome(
            environment_id=request.environment_id,
            status="failed",
            error_code=type(exc).__name__,
            error_message=str(exc)[:500],
        )
    return MailEnvironmentOutcome(
        environment_id=environment.environment_id,
        status=environment.status.value,
    )


@activity.defn
def delete_mail_environment(
    request: MailLifecycleInput,
) -> MailEnvironmentOutcome:
    service = build_mail_provisioning_service()
    try:
        environment = service.delete(
            request.environment_id, purge_data=request.purge_data
        )
    except MailProvisioningError as exc:
        return MailEnvironmentOutcome(
            environment_id=request.environment_id,
            status="failed",
            error_code=type(exc).__name__,
            error_message=str(exc)[:500],
        )
    return MailEnvironmentOutcome(
        environment_id=environment.environment_id,
        status=environment.status.value,
    )
