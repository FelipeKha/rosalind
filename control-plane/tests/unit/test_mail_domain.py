from __future__ import annotations

import uuid
from itertools import pairwise

import pytest

from rosalind_control_plane.domain.mail import (
    MailEnvironment,
    MailEnvironmentStatus,
    MalformedTransitionError,
    RuntimeType,
    can_transition,
    validate_transition,
)


def test_only_ready_is_routable() -> None:
    for status in MailEnvironmentStatus:
        environment = MailEnvironment(
            environment_id=uuid.uuid4(),
            account_id=uuid.uuid4(),
            status=status,
        )
        assert environment.is_routable is (status is MailEnvironmentStatus.READY)


def test_happy_path_transitions() -> None:
    path = [
        MailEnvironmentStatus.REQUESTED,
        MailEnvironmentStatus.PROVISIONING,
        MailEnvironmentStatus.READY,
        MailEnvironmentStatus.SUSPENDED,
        MailEnvironmentStatus.READY,
        MailEnvironmentStatus.DELETING,
        MailEnvironmentStatus.DELETED,
    ]
    for current, target in pairwise(path):
        assert can_transition(current, target)
        validate_transition(current, target)


def test_failed_can_retry_or_cleanup() -> None:
    assert can_transition(
        MailEnvironmentStatus.FAILED, MailEnvironmentStatus.PROVISIONING
    )
    assert can_transition(MailEnvironmentStatus.FAILED, MailEnvironmentStatus.DELETING)
    assert not can_transition(MailEnvironmentStatus.FAILED, MailEnvironmentStatus.READY)


def test_deleted_is_terminal() -> None:
    for target in MailEnvironmentStatus:
        assert not can_transition(MailEnvironmentStatus.DELETED, target)


@pytest.mark.parametrize(
    ("current", "target"),
    [
        (MailEnvironmentStatus.REQUESTED, MailEnvironmentStatus.READY),
        (MailEnvironmentStatus.PROVISIONING, MailEnvironmentStatus.SUSPENDED),
        (MailEnvironmentStatus.DELETING, MailEnvironmentStatus.READY),
        (MailEnvironmentStatus.SUSPENDED, MailEnvironmentStatus.PROVISIONING),
    ],
)
def test_invalid_transitions_raise(
    current: MailEnvironmentStatus, target: MailEnvironmentStatus
) -> None:
    assert not can_transition(current, target)
    with pytest.raises(MalformedTransitionError):
        validate_transition(current, target)


def test_defaults_use_docker_runtime() -> None:
    environment = MailEnvironment(
        environment_id=uuid.uuid4(),
        account_id=uuid.uuid4(),
        status=MailEnvironmentStatus.REQUESTED,
    )
    assert environment.runtime_type is RuntimeType.DOCKER
    assert environment.is_routable is False
