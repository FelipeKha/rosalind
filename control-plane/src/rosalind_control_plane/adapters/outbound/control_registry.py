"""Environment registry adapter backed by the control-plane database."""

from __future__ import annotations

import uuid

from sqlalchemy import create_engine, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from rosalind_control_plane.adapters.outbound.persistence.models import (
    Environment,
    EnvironmentServiceCredential,
    SourceCredential,
)
from rosalind_control_plane.application.ports.provisioning import (
    RegisteredSourceCredential,
)


class ControlEnvironmentRegistry:
    def __init__(self, control_database_url: str, engine: Engine | None = None) -> None:
        self._engine = engine or create_engine(control_database_url)

    def register(
        self,
        *,
        environment_id: uuid.UUID,
        user_id: uuid.UUID | None,
        deployment_type: str,
        postgres_cluster_id: str,
        database_name: str,
        region: str | None,
        credentials_secret_ref: str,
        status: str,
    ) -> None:
        with Session(self._engine) as session:
            session.add(
                Environment(
                    environment_id=environment_id,
                    user_id=user_id,
                    deployment_type=deployment_type,
                    postgres_cluster_id=postgres_cluster_id,
                    database_name=database_name,
                    region=region,
                    credentials_secret_ref=credentials_secret_ref,
                    status=status,
                )
            )
            session.commit()

    def find_active_for_account(
        self, account_id: uuid.UUID
    ) -> tuple[uuid.UUID, str] | None:
        with Session(self._engine) as session:
            row = session.execute(
                select(Environment.environment_id, Environment.database_name)
                .where(
                    Environment.user_id == account_id,
                    Environment.status == "active",
                )
                .order_by(Environment.created_at)
                .limit(1)
            ).first()
            if row is None:
                return None
            return uuid.UUID(str(row[0])), str(row[1])

    def set_status(self, environment_id: uuid.UUID, status: str) -> None:
        with Session(self._engine) as session:
            environment = session.get(Environment, environment_id)
            if environment is None:
                raise LookupError(f"environment {environment_id} not found")
            environment.status = status
            session.commit()

    def get_status(self, environment_id: uuid.UUID) -> str | None:
        with Session(self._engine) as session:
            environment = session.get(Environment, environment_id)
            return None if environment is None else environment.status

    def register_service_credential(
        self,
        *,
        environment_id: uuid.UUID,
        service: str,
        role_name: str,
        secret_ref: str,
    ) -> None:
        with Session(self._engine) as session:
            row = session.get(EnvironmentServiceCredential, (environment_id, service))
            if row is None:
                session.add(
                    EnvironmentServiceCredential(
                        environment_id=environment_id,
                        service=service,
                        role_name=role_name,
                        secret_ref=secret_ref,
                    )
                )
            else:
                row.role_name = role_name
                row.secret_ref = secret_ref
            session.commit()

    def list_service_role_names(self, environment_id: uuid.UUID) -> tuple[str, ...]:
        with Session(self._engine) as session:
            rows = session.execute(
                select(EnvironmentServiceCredential.role_name).where(
                    EnvironmentServiceCredential.environment_id == environment_id
                )
            ).scalars()
            return tuple(rows)

    def register_source_credential(
        self,
        *,
        environment_id: uuid.UUID,
        account_id: uuid.UUID,
        mailbox_address: str,
        stalwart_app_password_id: str | None,
        secret_ref: str,
    ) -> None:
        with Session(self._engine) as session:
            row = session.get(SourceCredential, (environment_id, account_id))
            if row is None:
                row = SourceCredential(
                    environment_id=environment_id,
                    account_id=account_id,
                    mailbox_address=mailbox_address,
                    stalwart_app_password_id=stalwart_app_password_id,
                    secret_ref=secret_ref,
                    status="active",
                )
                session.add(row)
            else:
                row.mailbox_address = mailbox_address
                row.stalwart_app_password_id = stalwart_app_password_id
                row.secret_ref = secret_ref
                row.status = "active"
            session.commit()

    def get_source_credential(
        self, environment_id: uuid.UUID, account_id: uuid.UUID
    ) -> RegisteredSourceCredential | None:
        with Session(self._engine) as session:
            row = session.get(SourceCredential, (environment_id, account_id))
            if row is None:
                return None
            return RegisteredSourceCredential(
                mailbox_address=row.mailbox_address,
                stalwart_app_password_id=row.stalwart_app_password_id,
                secret_ref=row.secret_ref,
            )
