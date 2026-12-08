"""Temporal activities for mail-environment lifecycle.

Activities are synchronous so blocking Docker/Postgres/S3 work runs in the
worker's thread pool. Known provisioning failures are returned as failed
outcomes; unexpected errors propagate so Temporal can retry.
"""

from __future__ import annotations

import logging

from temporalio import activity

from rosalind_control_plane.adapters.outbound.control_mail_upgrades import (
    ControlMailUpgrades,
)
from rosalind_control_plane.application.ports.stalwart import StalwartIdentity
from rosalind_control_plane.application.services.mail_provisioning import (
    MailProvisioningError,
    MailProvisioningRequest,
)
from rosalind_control_plane.composition import build_mail_provisioning_service
from rosalind_control_plane.config import settings
from rosalind_control_plane.domain.mail import CURRENT_MAIL_CONFIG_VERSION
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
    "upgrade_mail_environments",
]

logger = logging.getLogger("rosalind.control_plane.activities.mail")


@activity.defn
def upgrade_mail_environments() -> int:
    """Recreate ready environments that predate the shared SMTP edge."""
    service = build_mail_provisioning_service()
    upgrades = ControlMailUpgrades(settings.control_database_url)
    upgraded = 0
    for candidate in upgrades.list_pending(min_version=CURRENT_MAIL_CONFIG_VERSION):
        local_part, _, domain = candidate.mail_address.lower().partition("@")
        if not local_part or domain != settings.mail_domain:
            logger.warning(
                "mail_upgrade_skipped_address",
                extra={"environment_id": str(candidate.environment_id)},
            )
            continue
        try:
            service.upgrade(
                candidate.environment_id,
                StalwartIdentity(
                    domain=settings.mail_domain,
                    username=local_part,
                    issuer_url=candidate.issuer,
                    audience=settings.mail_audience,
                ),
            )
            upgraded += 1
        except MailProvisioningError as exc:
            logger.warning(
                "mail_upgrade_failed",
                extra={
                    "environment_id": str(candidate.environment_id),
                    "error": type(exc).__name__,
                },
            )
    logger.info("mail_environments_upgraded", extra={"count": upgraded})
    return upgraded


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
