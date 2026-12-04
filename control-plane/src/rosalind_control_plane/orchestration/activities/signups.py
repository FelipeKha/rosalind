"""Activity that finds signed-up accounts needing a mail environment."""

from __future__ import annotations

import logging
import re
from collections.abc import Sequence

from temporalio import activity

from rosalind_control_plane.adapters.outbound.control_signups import (
    ControlSignupRepository,
)
from rosalind_control_plane.application.ports.signups import SignupCandidate
from rosalind_control_plane.config import settings
from rosalind_control_plane.orchestration.contracts import MailProvisionInput

__all__ = ["build_provision_inputs", "list_mail_signups"]

_LOCAL_PART = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
_RESERVED = frozenset(
    {
        "admin",
        "postmaster",
        "abuse",
        "hostmaster",
        "webmaster",
        "security",
        "root",
        "noreply",
        "no-reply",
    }
)

logger = logging.getLogger("rosalind.control_plane.signups")


def build_provision_inputs(
    candidates: Sequence[SignupCandidate],
    *,
    domain: str,
    audience: str,
) -> list[MailProvisionInput]:
    requests: list[MailProvisionInput] = []
    for candidate in candidates:
        address = candidate.mail_address.strip().lower()
        local_part, separator, candidate_domain = address.partition("@")
        if (
            not separator
            or candidate_domain != domain
            or _LOCAL_PART.match(local_part) is None
            or local_part in _RESERVED
        ):
            logger.warning(
                "skipped_invalid_mail_address",
                extra={"account_id": str(candidate.account_id)},
            )
            continue
        requests.append(
            MailProvisionInput(
                account_id=candidate.account_id,
                operation_id=f"signup:{candidate.account_id}",
                domain=domain,
                username=local_part,
                issuer_url=candidate.issuer,
                audience=audience,
                claim_username="preferred_username",
            )
        )
    return requests


@activity.defn
def list_mail_signups() -> list[MailProvisionInput]:
    repository = ControlSignupRepository(settings.control_database_url)
    requests = build_provision_inputs(
        repository.list_unprovisioned(),
        domain=settings.mail_domain,
        audience=settings.mail_audience,
    )
    logger.info("mail_signup_candidates", extra={"count": len(requests)})
    return requests
