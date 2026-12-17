"""Authenticated onboarding API.

The API is deliberately small: authenticate with the shared identity package,
resolve the account/principal, start the existing Temporal provisioning
workflow, and expose the environment lifecycle status to the portal. It never
talks to Docker and never returns environment endpoints or secrets.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, status
from pydantic import BaseModel, Field
from rosalind_identity import (
    EnvironmentNotActiveError,
    EnvironmentNotFoundError,
    EnvironmentNotOwnedError,
    Principal,
)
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
from temporalio.service import RPCError

from rosalind_control_plane.adapters.outbound.control_connectors import (
    ControlConnectorGrantRegistry,
)
from rosalind_control_plane.adapters.outbound.control_mail_environments import (
    ControlMailEnvironmentRegistry,
)
from rosalind_control_plane.application.ports.connectors import (
    ConnectorGrant,
    ConnectorGrantRegistry,
)
from rosalind_control_plane.application.ports.signups import SignupCandidate
from rosalind_control_plane.config import Settings, settings
from rosalind_control_plane.domain.mail import MailEnvironment, MailEnvironmentStatus
from rosalind_control_plane.orchestration.activities.signups import (
    build_provision_inputs,
)
from rosalind_control_plane.orchestration.contracts import (
    MailProvisionInput,
    MailServerStatusInput,
    MailServerStatusOutcome,
    RestartMailServerInput,
)
from rosalind_control_plane.orchestration.workflows.mail import (
    ProvisionMailEnvironmentWorkflow,
)
from rosalind_control_plane.orchestration.workflows.mail_server import (
    InspectMailServerWorkflow,
    RestartMailServerWorkflow,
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


class ReprocessRequest(BaseModel):
    migration_id: uuid.UUID
    activate: bool = True
    batch_size: int = Field(default=50, ge=1, le=1000)


class ConnectorGrantModel(BaseModel):
    connection_id: uuid.UUID
    oauth_client_id: str
    client_display_name: str | None = None
    granted_scopes: list[str]
    status: str
    created_at: datetime
    last_used_at: datetime | None = None
    revoked_at: datetime | None = None
    revocation_reason: str | None = None

    @classmethod
    def from_grant(cls, grant: ConnectorGrant) -> ConnectorGrantModel:
        return cls(
            connection_id=grant.connection_id,
            oauth_client_id=grant.oauth_client_id,
            client_display_name=grant.client_display_name,
            granted_scopes=sorted(grant.granted_scopes),
            status=grant.status,
            created_at=grant.created_at,
            last_used_at=grant.last_used_at,
            revoked_at=grant.revoked_at,
            revocation_reason=grant.revocation_reason,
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
    connector_registry: ConnectorGrantRegistry | None = None,
    temporal_client: Any | None = None,
) -> FastAPI:
    config = config or settings
    authenticator = authenticator or _build_default_authenticator(config)
    registry = registry or ControlMailEnvironmentRegistry(config.control_database_url)
    connector_registry = connector_registry or ControlConnectorGrantRegistry(
        config.control_database_url
    )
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
            "mcp_url": config.portal_mcp_url,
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

    def _mail_restart_workflow_id(principal: Principal) -> str:
        return f"restart-mail-server:{principal.account_id}"

    def _mail_status_payload(
        principal: Principal,
        *,
        environment_status: str,
        runtime_status: str,
        healthy: bool,
        restarting: bool,
        detail: str | None = None,
        error_code: str | None = None,
        error_message: str | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "mail_address": principal.mail_address,
            "environment_status": environment_status,
            "runtime_status": runtime_status,
            "healthy": healthy,
            "restarting": restarting,
            "detail": detail,
            "error_code": error_code,
            "error_message": error_message,
        }
        return payload

    @app.get("/api/mail/server/status")
    async def mail_server_status(
        principal: Principal = Depends(principal_dependency),  # noqa: B008
    ) -> dict[str, Any]:
        environment = registry.find_live_for_account(principal.account_id)
        client = await _temporal()
        restart_status = await _workflow_status(
            client, _mail_restart_workflow_id(principal)
        )
        restarting = restart_status == "running"
        if environment is None:
            return _mail_status_payload(
                principal,
                environment_status="not_provisioned",
                runtime_status="missing",
                healthy=False,
                restarting=False,
                detail="no mail environment exists for this account",
            )
        if environment.status is not MailEnvironmentStatus.READY:
            return _mail_status_payload(
                principal,
                environment_status=environment.status.value,
                runtime_status="not_applicable",
                healthy=False,
                restarting=restarting,
                detail=f"mail environment is {environment.status.value}",
            )
        if restarting:
            return _mail_status_payload(
                principal,
                environment_status=environment.status.value,
                runtime_status="restarting",
                healthy=False,
                restarting=True,
            )
        try:
            handle = await client.start_workflow(
                InspectMailServerWorkflow.run,
                MailServerStatusInput(account_id=principal.account_id),
                id=f"inspect-mail-server:{principal.account_id}:{uuid.uuid4().hex}",
                task_queue=config.temporal_task_queue,
            )
            outcome = await handle.result()
            if not isinstance(outcome, MailServerStatusOutcome):
                raise RuntimeError("unexpected mail server status result")
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Mail server status is temporarily unavailable",
                headers={"Retry-After": "5"},
            ) from exc
        return _mail_status_payload(
            principal,
            environment_status=outcome.environment_status,
            runtime_status=outcome.runtime_status,
            healthy=outcome.healthy,
            restarting=False,
            detail=outcome.detail,
            error_code=outcome.error_code,
            error_message=outcome.error_message,
        )

    @app.post("/api/mail/server/restart")
    async def restart_mail_server(
        principal: Principal = Depends(principal_dependency),  # noqa: B008
    ) -> dict[str, Any]:
        environment = registry.find_live_for_account(principal.account_id)
        if environment is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="No mail environment exists for this account",
            )
        if environment.status not in (
            MailEnvironmentStatus.READY,
            MailEnvironmentStatus.FAILED,
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Mail environment is {environment.status.value}",
            )
        workflow_id = _mail_restart_workflow_id(principal)
        client = await _temporal()
        try:
            await client.start_workflow(
                RestartMailServerWorkflow.run,
                RestartMailServerInput(account_id=principal.account_id),
                id=workflow_id,
                task_queue=config.temporal_task_queue,
                id_reuse_policy=WorkflowIDReusePolicy.ALLOW_DUPLICATE,
            )
            status_value = "restarting"
        except WorkflowAlreadyStartedError:
            status_value = "already_restarting"
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Mail server restart is temporarily unavailable",
                headers={"Retry-After": "5"},
            ) from exc
        return {"workflow_id": workflow_id, "status": status_value}

    @app.get("/api/connectors", response_model=list[ConnectorGrantModel])
    def list_connectors(
        principal: Principal = Depends(principal_dependency),  # noqa: B008
    ) -> list[ConnectorGrantModel]:
        return [
            ConnectorGrantModel.from_grant(grant)
            for grant in connector_registry.list_for_account(principal.account_id)
        ]

    @app.delete(
        "/api/connectors/{connection_id}",
        status_code=status.HTTP_204_NO_CONTENT,
    )
    def revoke_connector(
        connection_id: uuid.UUID,
        principal: Principal = Depends(principal_dependency),  # noqa: B008
    ) -> None:
        revoked = connector_registry.revoke(
            connection_id, principal.account_id, "user_disconnect"
        )
        if not revoked:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Connector not found",
            )

    def _sync_workflow_id(principal: Principal) -> str:
        return f"source-account:{principal.account_id}"

    def _resolve_environment(principal: Principal) -> Any:
        try:
            return authenticator.resolve_environment(principal)
        except EnvironmentNotOwnedError as exc:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Environment is not owned by this account",
            ) from exc
        except EnvironmentNotFoundError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="No data environment is available",
            ) from exc
        except EnvironmentNotActiveError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Data environment is not active",
            ) from exc

    @app.post("/api/sync/start")
    async def start_sync(
        principal: Principal = Depends(principal_dependency),  # noqa: B008
    ) -> dict[str, Any]:
        environment = _resolve_environment(principal)
        workflow_id = _sync_workflow_id(principal)
        request = {
            "environment_id": str(environment.environment_id),
            "account_id": str(principal.account_id),
            "poll_seconds": config.sync_poll_seconds,
        }
        client = await _temporal()
        try:
            await client.start_workflow(
                config.source_workflow_type,
                request,
                id=workflow_id,
                task_queue=config.source_task_queue,
                id_reuse_policy=WorkflowIDReusePolicy.ALLOW_DUPLICATE_FAILED_ONLY,
            )
        except WorkflowAlreadyStartedError:
            # Idempotent start: the sync loop already exists.
            pass
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Sync orchestration is temporarily unavailable",
                headers={"Retry-After": "5"},
            ) from exc
        return {
            "workflow_id": workflow_id,
            "environment_id": str(environment.environment_id),
            "status": "started",
        }

    async def _signal_sync(principal: Principal, signal_name: str) -> dict[str, Any]:
        client = await _temporal()
        handle = client.get_workflow_handle(_sync_workflow_id(principal))
        try:
            await handle.signal(signal_name)
        except RPCError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No sync workflow to signal",
            ) from exc
        return {
            "workflow_id": _sync_workflow_id(principal),
            "signal": signal_name,
            "status": "signalled",
        }

    @app.post("/api/sync/pause")
    async def pause_sync(
        principal: Principal = Depends(principal_dependency),  # noqa: B008
    ) -> dict[str, Any]:
        return await _signal_sync(principal, "pause")

    @app.post("/api/sync/resume")
    async def resume_sync(
        principal: Principal = Depends(principal_dependency),  # noqa: B008
    ) -> dict[str, Any]:
        return await _signal_sync(principal, "resume")

    @app.post("/api/sync/stop")
    async def stop_sync(
        principal: Principal = Depends(principal_dependency),  # noqa: B008
    ) -> dict[str, Any]:
        return await _signal_sync(principal, "stop")

    @app.post("/api/sync/now")
    async def sync_now(
        principal: Principal = Depends(principal_dependency),  # noqa: B008
    ) -> dict[str, Any]:
        return await _signal_sync(principal, "sync_now")

    def _ingestion_workflow_id(principal: Principal) -> str:
        return f"prepare-ingestion:{principal.account_id}"

    @app.post("/api/ingestion/start")
    async def start_ingestion(
        principal: Principal = Depends(principal_dependency),  # noqa: B008
    ) -> dict[str, Any]:
        if not principal.mail_address:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="The identity token does not contain a mailbox address",
            )
        workflow_id = _ingestion_workflow_id(principal)
        client = await _temporal()
        try:
            await client.start_workflow(
                config.ingestion_prepare_workflow_type,
                {
                    "account_id": str(principal.account_id),
                    "mail_address": principal.mail_address,
                    "poll_seconds": config.sync_poll_seconds,
                },
                id=workflow_id,
                task_queue=config.temporal_task_queue,
                id_reuse_policy=WorkflowIDReusePolicy.ALLOW_DUPLICATE_FAILED_ONLY,
            )
            status_value = "started"
        except WorkflowAlreadyStartedError:
            status_value = "already_started"
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Ingestion orchestration is temporarily unavailable",
                headers={"Retry-After": "5"},
            ) from exc
        return {"workflow_id": workflow_id, "status": status_value}

    async def _workflow_status(client: Any, workflow_id: str) -> str:
        handle = client.get_workflow_handle(workflow_id)
        try:
            description = await handle.describe()
        except RPCError:
            return "not_started"
        run_status = getattr(description.status, "name", str(description.status))
        return str(run_status).lower()

    @app.get("/api/ingestion/status")
    async def ingestion_status(
        principal: Principal = Depends(principal_dependency),  # noqa: B008
    ) -> dict[str, Any]:
        environment = registry.find_live_for_account(principal.account_id)
        client = await _temporal()
        return {
            "mail_address": principal.mail_address,
            "mail_status": (
                environment.status.value if environment is not None else "requested"
            ),
            "mail_ready": (
                environment is not None and environment.status.value == "ready"
            ),
            "preparation_status": await _workflow_status(
                client, _ingestion_workflow_id(principal)
            ),
            "sync_status": await _workflow_status(client, _sync_workflow_id(principal)),
        }

    @app.get("/api/sync/status")
    async def sync_status(
        principal: Principal = Depends(principal_dependency),  # noqa: B008
    ) -> dict[str, Any]:
        workflow_id = _sync_workflow_id(principal)
        client = await _temporal()
        handle = client.get_workflow_handle(workflow_id)
        try:
            description = await handle.describe()
        except RPCError:
            return {"workflow_id": workflow_id, "status": "not_started"}
        run_status = getattr(description.status, "name", str(description.status))
        return {
            "workflow_id": workflow_id,
            "run_id": description.run_id,
            "status": run_status.lower(),
            "start_time": (
                description.start_time.isoformat()
                if description.start_time is not None
                else None
            ),
        }

    def _reprocess_workflow_id(
        migration_id: uuid.UUID, environment_id: uuid.UUID
    ) -> str:
        return f"reprocess:{environment_id}:{migration_id}"

    @app.post("/api/reprocess")
    async def request_reprocess(
        body: ReprocessRequest,
        principal: Principal = Depends(principal_dependency),  # noqa: B008
    ) -> dict[str, Any]:
        environment = _resolve_environment(principal)
        workflow_id = _reprocess_workflow_id(
            body.migration_id, environment.environment_id
        )
        client = await _temporal()
        try:
            await client.start_workflow(
                config.reprocess_workflow_type,
                {
                    "environment_id": str(environment.environment_id),
                    "migration_id": str(body.migration_id),
                    "batch_size": body.batch_size,
                    "activate": body.activate,
                },
                id=workflow_id,
                task_queue=config.maintenance_task_queue,
                id_reuse_policy=WorkflowIDReusePolicy.ALLOW_DUPLICATE_FAILED_ONLY,
            )
        except WorkflowAlreadyStartedError:
            pass
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Reprocessing is temporarily unavailable",
                headers={"Retry-After": "5"},
            ) from exc
        return {
            "workflow_id": workflow_id,
            "migration_id": str(body.migration_id),
            "status": "started",
        }

    @app.get("/api/reprocess/{migration_id}")
    async def reprocess_status(
        migration_id: uuid.UUID,
        principal: Principal = Depends(principal_dependency),  # noqa: B008
    ) -> dict[str, Any]:
        environment = _resolve_environment(principal)
        workflow_id = _reprocess_workflow_id(migration_id, environment.environment_id)
        client = await _temporal()
        handle = client.get_workflow_handle(workflow_id)
        try:
            description = await handle.describe()
        except RPCError:
            return {"workflow_id": workflow_id, "status": "not_started"}
        run_status = getattr(description.status, "name", str(description.status))
        return {
            "workflow_id": workflow_id,
            "status": run_status.lower(),
            "run_id": description.run_id,
        }

    return app
