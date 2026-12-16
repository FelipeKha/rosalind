"""Activities that inspect and manually restart a user's mail server."""

from __future__ import annotations

import logging

from temporalio import activity

from rosalind_control_plane.adapters.outbound.control_mail_environments import (
    ControlMailEnvironmentRegistry,
)
from rosalind_control_plane.application.ports.stalwart import StalwartIdentity
from rosalind_control_plane.application.services.mail_provisioning import (
    MailProvisioningError,
)
from rosalind_control_plane.composition import build_mail_provisioning_service
from rosalind_control_plane.config import settings
from rosalind_control_plane.domain.mail import MailEnvironmentStatus
from rosalind_control_plane.orchestration.contracts import (
    MailServerStatusInput,
    MailServerStatusOutcome,
    RestartMailServerInput,
)

__all__ = ["inspect_mail_server", "restart_mail_server"]

logger = logging.getLogger("rosalind.control_plane.activities.mail_server")


def _runtime_label(running: bool, detail: str | None) -> str:
    if running:
        return "running"
    if detail == "missing":
        return "missing"
    return "stopped"


@activity.defn
def inspect_mail_server(request: MailServerStatusInput) -> MailServerStatusOutcome:
    registry = ControlMailEnvironmentRegistry(settings.control_database_url)
    environment = registry.find_live_for_account(request.account_id)
    if environment is None:
        return MailServerStatusOutcome(
            environment_status="not_provisioned",
            runtime_status="missing",
            healthy=False,
            detail="no mail environment exists for this account",
        )
    if environment.status is not MailEnvironmentStatus.READY:
        return MailServerStatusOutcome(
            environment_status=environment.status.value,
            runtime_status="not_applicable",
            healthy=False,
            detail=f"mail environment is {environment.status.value}",
        )

    service = build_mail_provisioning_service()
    status = service.runtime_status(environment.environment_id)
    return MailServerStatusOutcome(
        environment_status="ready",
        runtime_status=_runtime_label(status.running, status.detail),
        healthy=status.healthy,
        detail=status.detail,
    )


@activity.defn
def restart_mail_server(request: RestartMailServerInput) -> MailServerStatusOutcome:
    registry = ControlMailEnvironmentRegistry(settings.control_database_url)
    environment = registry.find_live_for_account(request.account_id)
    if environment is None:
        return MailServerStatusOutcome(
            environment_status="not_provisioned",
            runtime_status="missing",
            healthy=False,
            error_code="not_provisioned",
            error_message="No mail environment exists for this account",
        )
    if environment.status not in (
        MailEnvironmentStatus.READY,
        MailEnvironmentStatus.FAILED,
    ):
        return MailServerStatusOutcome(
            environment_status=environment.status.value,
            runtime_status="not_applicable",
            healthy=False,
            error_code="not_restartable",
            error_message=(
                f"Mail environment is {environment.status.value} "
                "and cannot be restarted"
            ),
        )

    identity = registry.mail_identity_for_account(request.account_id)
    if identity is None:
        return MailServerStatusOutcome(
            environment_status=environment.status.value,
            runtime_status="not_applicable",
            healthy=False,
            error_code="mail_identity_missing",
            error_message="No mailbox address is associated with this account",
        )
    mail_address, issuer = identity
    local_part, separator, domain = mail_address.strip().lower().partition("@")
    if not separator or domain != settings.mail_domain:
        return MailServerStatusOutcome(
            environment_status=environment.status.value,
            runtime_status="not_applicable",
            healthy=False,
            error_code="mail_identity_invalid",
            error_message="The account mailbox is not in the managed mail domain",
        )

    service = build_mail_provisioning_service()
    try:
        updated = service.restart(
            environment.environment_id,
            StalwartIdentity(
                domain=domain,
                username=local_part,
                issuer_url=issuer,
                audience=settings.mail_audience,
            ),
        )
    except MailProvisioningError as exc:
        logger.warning(
            "mail_server_restart_failed",
            extra={
                "account_id": str(request.account_id),
                "error": type(exc).__name__,
            },
        )
        return MailServerStatusOutcome(
            environment_status=MailEnvironmentStatus.FAILED.value,
            runtime_status="stopped",
            healthy=False,
            error_code="restart_failed",
            error_message=(
                "Mail server restart failed; check shared mail infrastructure"
            ),
        )
    except Exception as exc:  # noqa: BLE001 - sanitize infrastructure errors
        logger.warning(
            "mail_server_restart_error",
            extra={
                "account_id": str(request.account_id),
                "error": type(exc).__name__,
            },
        )
        return MailServerStatusOutcome(
            environment_status=environment.status.value,
            runtime_status="unknown",
            healthy=False,
            error_code="restart_error",
            error_message="Mail server restart failed unexpectedly",
        )

    status = service.runtime_status(updated.environment_id)
    return MailServerStatusOutcome(
        environment_status=updated.status.value,
        runtime_status=_runtime_label(status.running, status.detail),
        healthy=status.healthy,
        detail=status.detail,
        error_code=None if status.running else "restart_incomplete",
        error_message=None if status.running else "Mail server did not start",
    )
