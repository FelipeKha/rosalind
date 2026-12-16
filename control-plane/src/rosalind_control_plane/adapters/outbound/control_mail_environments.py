"""Control-plane mail environment registry adapter."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import create_engine, select
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from rosalind_control_plane.adapters.outbound.persistence.models import (
    MailEnvironment as MailEnvironmentRow,
)
from rosalind_control_plane.adapters.outbound.persistence.models import (
    Principal as PrincipalRow,
)
from rosalind_control_plane.application.ports.mail_environments import (
    ProvisioningDetails,
)
from rosalind_control_plane.domain.mail import (
    MailEnvironment,
    MailEnvironmentStatus,
    RuntimeType,
)

__all__ = ["ControlMailEnvironmentRegistry"]


class ControlMailEnvironmentRegistry:
    def __init__(self, control_database_url: str, engine: Engine | None = None) -> None:
        self._engine = engine or create_engine(control_database_url, pool_pre_ping=True)

    def create(
        self,
        *,
        account_id: uuid.UUID,
        provisioning_operation_id: str,
        runtime_type: RuntimeType = RuntimeType.DOCKER,
    ) -> MailEnvironment:
        existing = self.get_by_operation_id(provisioning_operation_id)
        if existing is not None:
            return existing
        if self.find_live_for_account(account_id) is not None:
            raise ValueError(
                f"account {account_id} already has a live mail environment"
            )

        row = MailEnvironmentRow(
            account_id=account_id,
            status=MailEnvironmentStatus.REQUESTED.value,
            runtime_type=runtime_type.value,
            provisioning_operation_id=provisioning_operation_id,
        )
        with Session(self._engine) as session:
            session.add(row)
            try:
                session.commit()
            except IntegrityError:
                session.rollback()
                raced = self.get_by_operation_id(provisioning_operation_id)
                if raced is None:
                    raise
                return raced
            return _to_domain(row)

    def get(self, environment_id: uuid.UUID) -> MailEnvironment:
        with Session(self._engine) as session:
            row = session.get(MailEnvironmentRow, environment_id)
            if row is None:
                raise LookupError(f"mail environment {environment_id} not found")
            return _to_domain(row)

    def find_live_for_account(self, account_id: uuid.UUID) -> MailEnvironment | None:
        with Session(self._engine) as session:
            row = session.scalars(
                select(MailEnvironmentRow)
                .where(
                    MailEnvironmentRow.account_id == account_id,
                    MailEnvironmentRow.status != MailEnvironmentStatus.DELETED.value,
                )
                .order_by(MailEnvironmentRow.created_at.desc())
                .limit(1)
            ).first()
            return None if row is None else _to_domain(row)

    def mail_identity_for_account(
        self, account_id: uuid.UUID
    ) -> tuple[str, str] | None:
        """Return ``(mail_address, issuer)`` for the account's mailbox, if any."""
        with Session(self._engine) as session:
            row = session.execute(
                select(PrincipalRow.mail_address, PrincipalRow.issuer)
                .where(
                    PrincipalRow.account_id == account_id,
                    PrincipalRow.mail_address.is_not(None),
                )
                .order_by(PrincipalRow.created_at)
                .limit(1)
            ).first()
            if row is None or not row[0]:
                return None
            return str(row[0]), str(row[1])

    def list_ready(self) -> tuple[MailEnvironment, ...]:
        with Session(self._engine) as session:
            rows = session.scalars(
                select(MailEnvironmentRow)
                .where(
                    MailEnvironmentRow.status == MailEnvironmentStatus.READY.value,
                )
                .order_by(MailEnvironmentRow.created_at)
            ).all()
            return tuple(_to_domain(row) for row in rows)

    def get_by_operation_id(
        self, provisioning_operation_id: str
    ) -> MailEnvironment | None:
        with Session(self._engine) as session:
            row = session.scalars(
                select(MailEnvironmentRow).where(
                    MailEnvironmentRow.provisioning_operation_id
                    == provisioning_operation_id
                )
            ).first()
            return None if row is None else _to_domain(row)

    def update_details(
        self, environment_id: uuid.UUID, details: ProvisioningDetails
    ) -> None:
        with Session(self._engine) as session:
            row = self._require(session, environment_id)
            row.runtime_ref = details.runtime_ref
            row.private_endpoint = details.private_endpoint
            row.lmtp_host = details.lmtp_host
            row.lmtp_port = details.lmtp_port
            row.volume_ref = details.volume_ref
            row.postgres_cluster_id = details.postgres_cluster_id
            row.database_name = details.database_name
            row.database_secret_ref = details.database_secret_ref
            row.s3_bucket = details.s3_bucket
            row.s3_secret_ref = details.s3_secret_ref
            row.object_prefix = details.object_prefix
            row.config_ref = details.config_ref
            if details.config_version is not None:
                row.config_version = details.config_version
            session.commit()

    def update_status(
        self,
        environment_id: uuid.UUID,
        status: MailEnvironmentStatus,
        *,
        failure_code: str | None = None,
        failure_message: str | None = None,
    ) -> None:
        with Session(self._engine) as session:
            row = self._require(session, environment_id)
            row.status = status.value
            row.failure_code = failure_code
            row.failure_message = failure_message
            session.commit()

    def record_readiness(
        self, environment_id: uuid.UUID, *, ok: bool, at: datetime
    ) -> None:
        with Session(self._engine) as session:
            row = self._require(session, environment_id)
            row.last_readiness_ok = ok
            row.last_readiness_at = at
            session.commit()

    @staticmethod
    def _require(session: Session, environment_id: uuid.UUID) -> MailEnvironmentRow:
        row = session.get(MailEnvironmentRow, environment_id)
        if row is None:
            raise LookupError(f"mail environment {environment_id} not found")
        return row


def _to_domain(row: MailEnvironmentRow) -> MailEnvironment:
    return MailEnvironment(
        environment_id=row.environment_id,
        account_id=row.account_id,
        status=MailEnvironmentStatus(row.status),
        runtime_type=RuntimeType(row.runtime_type),
        runtime_ref=row.runtime_ref,
        private_endpoint=row.private_endpoint,
        lmtp_host=row.lmtp_host,
        lmtp_port=row.lmtp_port,
        volume_ref=row.volume_ref,
        postgres_cluster_id=row.postgres_cluster_id,
        database_name=row.database_name,
        database_secret_ref=row.database_secret_ref,
        s3_bucket=row.s3_bucket,
        s3_secret_ref=row.s3_secret_ref,
        object_prefix=row.object_prefix,
        config_ref=row.config_ref,
        config_version=row.config_version,
        provisioning_operation_id=row.provisioning_operation_id,
        last_readiness_at=row.last_readiness_at,
        last_readiness_ok=row.last_readiness_ok,
        failure_code=row.failure_code,
        failure_message=row.failure_message,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )
