"""Retrieve one email's bounded content for an authorized account."""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from rosalind_retrieval.application.ports import (
    EnvironmentResolver,
    UnitOfWorkFactory,
)
from rosalind_retrieval.domain.email import EmailContent

__all__ = ["EmailContentConfig", "EmailContentService"]


@dataclass(frozen=True, slots=True)
class EmailContentConfig:
    max_chars: int


class EmailContentService:
    def __init__(
        self,
        *,
        config: EmailContentConfig,
        environment_resolver: EnvironmentResolver,
        uow_factory: UnitOfWorkFactory,
    ) -> None:
        self._config = config
        self._environments = environment_resolver
        self._uow_factory = uow_factory

    def get_email(
        self, account_id: uuid.UUID, resource_id: uuid.UUID
    ) -> EmailContent | None:
        environment = self._environments.resolve(account_id)
        with self._uow_factory(environment) as uow:
            scope = uow.source_account_ids()
            if not scope:
                return None
            return uow.get_email(
                resource_id=resource_id,
                source_account_ids=scope,
                max_chars=self._config.max_chars,
            )
