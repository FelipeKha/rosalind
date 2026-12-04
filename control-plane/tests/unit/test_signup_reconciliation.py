from __future__ import annotations

import uuid

from rosalind_control_plane.application.ports.signups import SignupCandidate
from rosalind_control_plane.orchestration.activities.signups import (
    build_provision_inputs,
)

DOMAIN = "rosalind.test"
AUDIENCE = "stalwart-mail"


def _candidate(address: str, account_id: uuid.UUID | None = None) -> SignupCandidate:
    return SignupCandidate(
        account_id=account_id or uuid.uuid4(),
        issuer="http://issuer.example/realms/rosalind",
        mail_address=address,
    )


def test_builds_provision_input_from_chosen_address() -> None:
    account_id = uuid.uuid4()
    candidates = [_candidate("alice@rosalind.test", account_id)]

    requests = build_provision_inputs(candidates, domain=DOMAIN, audience=AUDIENCE)

    assert len(requests) == 1
    request = requests[0]
    assert request.account_id == account_id
    assert request.operation_id == f"signup:{account_id}"
    assert request.domain == DOMAIN
    assert request.username == "alice"
    assert request.issuer_url == "http://issuer.example/realms/rosalind"
    assert request.audience == AUDIENCE
    assert request.claim_username == "preferred_username"


def test_lowercases_and_trims_the_address() -> None:
    requests = build_provision_inputs(
        [_candidate("  Alice@Rosalind.Test  ")], domain=DOMAIN, audience=AUDIENCE
    )

    assert len(requests) == 1
    assert requests[0].username == "alice"


def test_skips_wrong_domain_and_reserved_names() -> None:
    requests = build_provision_inputs(
        [
            _candidate("alice@example.test"),
            _candidate("admin@rosalind.test"),
            _candidate("postmaster@rosalind.test"),
            _candidate("not-an-address"),
        ],
        domain=DOMAIN,
        audience=AUDIENCE,
    )

    assert requests == []
