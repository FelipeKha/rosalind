"""Authenticated onboarding API.

The API is deliberately small: authenticate with the shared identity package,
resolve the account/principal, start the existing Temporal provisioning
workflow, and expose the environment lifecycle status to the portal. It never
talks to Docker and never returns environment endpoints or secrets.
"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, status
from rosalind_identity import Principal
from rosalind_identity.adapters.inbound.fastapi import require_principal
from rosalind_identity.adapters.outbound.control_postgres import (
    ControlAccountRepository,
    ControlEnvironmentRepository,
)
from rosalind_identity.adapters.outbound.oidc import OIDCJWKSVerifier
from rosalind_identity.application.authenticator import Authenticator
from temporalio.client import Client
from temporalio.common import WorkflowIDReusePolicy
from temporalio.exceptions import WorkflowAlreadyStartedError

from rosalind_control_plane.adapters.outbound.control_mail_environments import (
    ControlMailEnvironmentRegistry,
)
from rosalind_control_plane.application.ports.signups import SignupCandidate
from rosalind_control_plane.config import Settings, settings
from rosalind_control_plane.domain.mail import MailEnvironment, MailEnvironmentStatus
from rosalind_control_plane.orchestration.activities.signups import (
    build_provision_inputs,
)
from rosalind_control_plane.orchestration.contracts import MailProvisionInput
from rosalind_control_plane.orchestration.workflows.mail import (
    ProvisionMailEnvironmentWorkflow,
)

__all__ = ["create_app"]

_STARTABLE_STATUSES = frozenset(
    {
        MailEnvironmentStatus.READY,
        MailEnvironmentStatus.REQUESTED,
        MailEnvironmentStatus.PROVISIONING,
        MailEnvironmentStatus.SUSPENDED,
        MailEnvironmentStatus.DELETING,
    }
)


def _status_payload(
    config: Settings,
    principal: Principal,
    environment: MailEnvironment | None,
) -> dict[str, Any]:
    environment_status = (
        environment.status.value if environment is not None else "requested"
    )
    ready = (
        environment is not None and environment.status is MailEnvironmentStatus.READY
    )
    payload: dict[str, Any] = {
        "mail_address": principal.mail_address,
        "status": environment_status,
        "ready": ready,
        "retry_after_seconds": 0 if ready else 2,
        "bulwark_url": config.portal_bulwark_url,
    }
    if environment is not None and environment.failure_code:
        payload["failure_code"] = environment.failure_code
    return payload


def _provision_input(config: Settings, principal: Principal) -> MailProvisionInput:
    if not principal.mail_address:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The identity token does not contain a mailbox address",
        )
    inputs = build_provision_inputs(
        [
            SignupCandidate(
                account_id=principal.account_id,
                issuer=principal.issuer,
                mail_address=principal.mail_address,
            )
        ],
        domain=config.mail_domain,
        audience=config.mail_audience,
    )
    if not inputs:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The mailbox address is not allowed",
        )
    return inputs[0]


def _build_default_authenticator(config: Settings) -> Authenticator:
    verifier = OIDCJWKSVerifier(
        issuer=config.control_api_issuer,
        audience=config.control_api_audience,
        jwks_url=config.control_api_jwks_url,
    )
    return Authenticator(
        verifier=verifier,
        accounts=ControlAccountRepository(
            control_database_url=config.control_database_url
        ),
        environments=ControlEnvironmentRepository(
            control_database_url=config.control_database_url
        ),
    )


def create_app(
    config: Settings | None = None,
    *,
    authenticator: Authenticator | None = None,
    registry: Any | None = None,
    temporal_client: Any | None = None,
) -> FastAPI:
    config = config or settings
    authenticator = authenticator or _build_default_authenticator(config)
    registry = registry or ControlMailEnvironmentRegistry(config.control_database_url)
    principal_dependency = require_principal(
        authenticator, scope=config.control_api_scope
    )

    app = FastAPI(title="Rosalind Onboarding API", version="0.1.0")
    app.state.config = config
    app.state.registry = registry
    app.state.temporal_client = temporal_client

    async def _temporal() -> Any:
        client = app.state.temporal_client
        if client is None:
            client = await Client.connect(
                config.temporal_address,
                namespace=config.temporal_namespace,
            )
            app.state.temporal_client = client
        return client

    async def _start_workflow(request: MailProvisionInput, workflow_id: str) -> None:
        client = await _temporal()
        try:
            await client.start_workflow(
                ProvisionMailEnvironmentWorkflow.run,
                request,
                id=workflow_id,
                task_queue=config.temporal_task_queue,
                id_reuse_policy=WorkflowIDReusePolicy.ALLOW_DUPLICATE_FAILED_ONLY,
            )
        except WorkflowAlreadyStartedError:
            return

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/portal/config")
    def portal_config() -> dict[str, str]:
        return {
            "keycloak_url": config.portal_keycloak_url,
            "keycloak_realm": config.portal_keycloak_realm,
            "client_id": config.portal_client_id,
            "bulwark_url": config.portal_bulwark_url,
        }

    @app.post("/api/mail/onboarding/ensure")
    async def ensure_onboarding(
        principal: Principal = Depends(principal_dependency),  # noqa: B008
    ) -> dict[str, Any]:
        request = _provision_input(config, principal)
        environment = registry.find_live_for_account(principal.account_id)

        if environment is not None and environment.status in _STARTABLE_STATUSES:
            return _status_payload(config, principal, environment)

        workflow_id = (
            f"provision-mail:{principal.account_id}"
            if environment is None
            else f"provision-mail:{principal.account_id}:retry:{uuid.uuid4().hex}"
        )
        try:
            await _start_workflow(request, workflow_id)
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Provisioning is temporarily unavailable",
                headers={"Retry-After": "5"},
            ) from exc
        return _status_payload(config, principal, environment)

    @app.get("/api/mail/onboarding/status")
    def onboarding_status(
        principal: Principal = Depends(principal_dependency),  # noqa: B008
    ) -> dict[str, Any]:
        environment = registry.find_live_for_account(principal.account_id)
        return _status_payload(config, principal, environment)

    return app
