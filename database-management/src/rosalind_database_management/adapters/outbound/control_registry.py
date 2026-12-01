"""Environment registry adapter backed by the control-plane database."""

from __future__ import annotations

import uuid

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from rosalind_database_management.adapters.outbound.persistence.models import (
    Environment,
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
