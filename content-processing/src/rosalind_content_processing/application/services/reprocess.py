"""Controlled reprocessing with a new processing profile.

Reprocessing reads the captured raw message (not the source provider) and
produces new derived rows for the new profile. The old profile's rows are
retained for rollback; downstream consumers select the active profile.
"""

from __future__ import annotations

from dataclasses import dataclass

from rosalind_content_processing.application.ports.environments import (
    DataEnvironment,
)
from rosalind_content_processing.application.ports.extraction import (
    ContentUnitOfWork,
)
from rosalind_content_processing.application.services.process_email import (
    ProcessEmailService,
)
from rosalind_content_processing.domain.profile import ProcessingProfileSpec


@dataclass(frozen=True, slots=True)
class ReprocessOutcome:
    target_count: int = 0
    processed: int = 0
    already_processed: int = 0
    stale: int = 0
    skipped: int = 0


class ReprocessService:
    def __init__(self, processor: ProcessEmailService) -> None:
        self._processor = processor

    def reprocess(
        self,
        *,
        uow: ContentUnitOfWork,
        environment: DataEnvironment,
        source_profile_fingerprint: str,
        new_profile: ProcessingProfileSpec,
    ) -> ReprocessOutcome:
        source_profile_id = uow.profiles.get_by_fingerprint(source_profile_fingerprint)
        if source_profile_id is None:
            return ReprocessOutcome()

        targets = uow.extractions.list_resources_for_profile(source_profile_id)
        counters = {
            "processed": 0,
            "already_processed": 0,
            "stale": 0,
            "skipped": 0,
        }
        for resource_id, generation in targets:
            outcome = self._processor.process(
                uow=uow,
                environment=environment,
                resource_id=resource_id,
                expected_generation=generation,
                expected_content_hash=None,
                profile=new_profile,
            )
            if outcome.status in counters:
                counters[outcome.status] += 1
        return ReprocessOutcome(target_count=len(targets), **counters)
