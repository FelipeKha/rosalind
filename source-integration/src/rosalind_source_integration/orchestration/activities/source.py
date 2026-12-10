"""Source-integration activities.

Activities own all external I/O: resolving the environment, JMAP, PostgreSQL,
object storage and Temporal handoff. Workflows only pass identifiers.
For local development the connector uses the configured single account; a
per-account credential resolver is a later refinement.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from pathlib import Path

from rosalind_contracts import EventType
from rosalind_identity import SourceCredential
from rosalind_identity.adapters.outbound.control_postgres import (
    ControlEnvironmentRepository,
)
from rosalind_identity.adapters.outbound.secrets import FileSecretProvider
from temporalio import activity

from rosalind_source_integration.adapters.outbound.environments import (
    ControlEnvironmentResolver,
    EnvironmentNotFoundError,
)
from rosalind_source_integration.adapters.outbound.jmap import JmapClient
from rosalind_source_integration.adapters.outbound.object_storage import (
    S3ObjectStorage,
)
from rosalind_source_integration.adapters.outbound.persistence import (
    SourceAccount,
    SourceUnitOfWork,
    create_session_factory,
)
from rosalind_source_integration.adapters.outbound.temporal_publisher import (
    TemporalEventPublisher,
    get_temporal_client,
)
from rosalind_source_integration.application.ports.environments import (
    DataEnvironment,
)
from rosalind_source_integration.application.services.email_sync import (
    EmailSyncService,
    SyncOutcome,
)
from rosalind_source_integration.application.services.outbox_relay import OutboxRelay
from rosalind_source_integration.application.services.raw_capture import (
    CaptureBatchOutcome,
    RawMessageCapture,
)
from rosalind_source_integration.config import settings
from rosalind_source_integration.orchestration.contracts import (
    CapturePendingInput,
    DispatchOutboxInput,
    EnsureSourceAccountInput,
    EnsureSourceAccountResult,
    IncrementalSyncInput,
    InitialSyncInput,
)
from rosalind_source_integration.orchestration.retry import classify_activity_errors

_SOURCE_TYPE = "stalwart_jmap"


def _resolve(environment_id: uuid.UUID) -> DataEnvironment:
    resolver = ControlEnvironmentResolver(
        control_database_url=settings.control_database_url,
        admin_database_url=settings.database_admin_url,
        credential_mode=settings.database_credential_mode,
        secret_provider=(
            FileSecretProvider(Path(settings.secret_root))
            if settings.database_credential_mode == "service"
            else None
        ),
    )
    return resolver.resolve(environment_id)


def _assert_owned(account_id: uuid.UUID, environment_id: uuid.UUID) -> None:
    """Re-check that the environment belongs to the account and is active."""
    repository = ControlEnvironmentRepository(
        control_database_url=settings.control_database_url
    )
    repository.resolve_for_account(account_id, requested_environment_id=environment_id)


def _source_credential(account_id: uuid.UUID) -> SourceCredential | None:
    repository = ControlEnvironmentRepository(
        control_database_url=settings.control_database_url
    )
    return repository.resolve_source_credential(account_id)


def _connector(source_account: SourceAccount | None = None) -> JmapClient:
    if settings.jmap_credential_mode == "source_account":
        if source_account is None or not source_account.provider_account_id:
            raise EnvironmentNotFoundError("source account is not resolved")
        secret = FileSecretProvider(Path(settings.secret_root)).get_secret(
            source_account.credential_secret_ref
        )
        base_url = source_account.endpoint_reference or settings.internal_jmap_url
        username = source_account.provider_account_id
        password = secret
    else:
        base_url = settings.jmap_base_url
        username = settings.jmap_username
        password = settings.jmap_password
    return JmapClient(
        base_url=base_url,
        username=username,
        password=password,
        timeout_seconds=settings.jmap_timeout_seconds,
        verify_tls=settings.jmap_verify_tls,
        ca_bundle=settings.jmap_ca_bundle or None,
        client_cert=settings.jmap_client_cert or None,
        client_key=settings.jmap_client_key or None,
        query_page_size=settings.jmap_query_page_size,
        max_get_batch=settings.jmap_max_get_batch,
        max_message_bytes=settings.jmap_max_message_bytes,
        rewrite_session_urls=settings.jmap_rewrite_session_urls,
    )


def _load_source_account(
    unit: SourceUnitOfWork, source_account_id: uuid.UUID
) -> SourceAccount | None:
    if settings.jmap_credential_mode != "source_account":
        return None
    account = unit.accounts.get(source_account_id)
    if account is None:
        raise EnvironmentNotFoundError(f"source account {source_account_id} not found")
    return account


def _storage() -> S3ObjectStorage:
    return S3ObjectStorage(
        bucket=settings.s3_bucket,
        endpoint_url=settings.s3_endpoint,
        access_key=settings.s3_access_key,
        secret_key=settings.s3_secret_key,
        region=settings.s3_region,
    )


@activity.defn
@classify_activity_errors
def ensure_source_account(
    request: EnsureSourceAccountInput,
) -> EnsureSourceAccountResult:
    """Resolve or create the provider source account for this environment.

    The Rosalind account is verified against the environment, then mapped to a
    durable ``source_accounts`` row. All later stages use the source-account id,
    not the Rosalind account id.
    """
    _assert_owned(request.account_id, request.environment_id)
    environment = _resolve(request.environment_id)
    factory = create_session_factory(environment.database_url)

    if settings.jmap_credential_mode == "source_account":
        credential = _source_credential(request.account_id)
        if credential is None:
            raise EnvironmentNotFoundError(
                "no source credential is provisioned for this account"
            )
        provider_account_id = credential.mailbox_address
        endpoint_reference = settings.internal_jmap_url
        credential_secret_ref = credential.secret_ref
    else:
        provider_account_id = str(request.account_id)
        endpoint_reference = settings.jmap_base_url
        credential_secret_ref = f"source/{request.environment_id}/{provider_account_id}"

    with SourceUnitOfWork(factory) as unit:
        existing = unit.accounts.get_by_provider(
            environment_id=request.environment_id,
            source_type=_SOURCE_TYPE,
            provider_account_id=provider_account_id,
        )
        if existing is not None:
            return EnsureSourceAccountResult(source_account_id=existing.id)
        created = unit.accounts.add(
            environment_id=request.environment_id,
            source_type=_SOURCE_TYPE,
            account_name=provider_account_id,
            endpoint_reference=endpoint_reference,
            credential_secret_ref=credential_secret_ref,
            provider_account_id=provider_account_id,
        )
        unit.commit()
        return EnsureSourceAccountResult(source_account_id=created.id)


@activity.defn
@classify_activity_errors
async def sync_initial(request: InitialSyncInput) -> SyncOutcome:
    _assert_owned(request.account_id, request.environment_id)
    environment = _resolve(request.environment_id)
    factory = create_session_factory(environment.database_url)
    with SourceUnitOfWork(factory) as unit:
        connector = _connector(_load_source_account(unit, request.source_account_id))
        async with connector:
            return await EmailSyncService(
                page_limit=settings.jmap_query_page_size
            ).initial_sync(
                unit,
                connector,
                account_id=request.source_account_id,
                environment_id=request.environment_id,
            )


@activity.defn
@classify_activity_errors
async def sync_incremental(request: IncrementalSyncInput) -> SyncOutcome:
    _assert_owned(request.account_id, request.environment_id)
    environment = _resolve(request.environment_id)
    factory = create_session_factory(environment.database_url)
    with SourceUnitOfWork(factory) as unit:
        connector = _connector(_load_source_account(unit, request.source_account_id))
        async with connector:
            return await EmailSyncService().sync_email_changes(
                unit,
                connector,
                account_id=request.source_account_id,
                environment_id=request.environment_id,
            )


@activity.defn
@classify_activity_errors
async def capture_pending(request: CapturePendingInput) -> CaptureBatchOutcome:
    _assert_owned(request.account_id, request.environment_id)
    environment = _resolve(request.environment_id)
    factory = create_session_factory(environment.database_url)
    capture = RawMessageCapture(
        _storage(), max_message_bytes=settings.jmap_max_message_bytes
    )
    with SourceUnitOfWork(factory) as unit:
        connector = _connector(_load_source_account(unit, request.source_account_id))
        async with connector:
            return await capture.capture_pending(
                environment=environment,
                connector=connector,
                uow=unit,
                account_id=request.source_account_id,
                limit=request.limit,
            )


def _content_workflow_id(event: Mapping[str, object], workflow_type: str) -> str:
    """Derive a generation-stable id so duplicate dispatch is a no-op."""
    payload = event.get("payload")
    generation = payload.get("source_generation") if isinstance(payload, dict) else None
    source_account_id = event.get("source_account_id")
    resource_id = event.get("resource_id")
    if event.get("event_type") == EventType.SOURCE_EMAIL_DESTROYED.value:
        return f"delete-email:{source_account_id}:{resource_id}:{generation}"
    return f"process-email:{source_account_id}:{resource_id}:{generation}"


@activity.defn
@classify_activity_errors
async def dispatch_outbox(request: DispatchOutboxInput) -> int:
    _assert_owned(request.account_id, request.environment_id)
    environment = _resolve(request.environment_id)
    factory = create_session_factory(environment.database_url)
    client = await get_temporal_client()
    publisher = TemporalEventPublisher(
        client,
        id_prefix=f"content:{request.environment_id}",
        task_queue=settings.content_task_queue,
        workflow_types={
            EventType.SOURCE_EMAIL_RAW_CAPTURED.value: (
                settings.process_email_workflow_type
            ),
            EventType.SOURCE_EMAIL_DESTROYED.value: (
                settings.delete_email_content_workflow_type
            ),
        },
        workflow_id_builder=_content_workflow_id,
    )
    relay = OutboxRelay(
        publisher,
        max_attempts=settings.outbox_max_attempts,
        retry_base_seconds=settings.outbox_retry_base_seconds,
        retry_max_seconds=settings.outbox_retry_max_seconds,
        lease_seconds=settings.outbox_lease_seconds,
    )
    with SourceUnitOfWork(factory) as unit:
        return await relay.relay(unit, limit=request.limit)
