"""Port for the internal mail PKI used for LMTP mutual TLS.

A single internal CA signs one server certificate per mail environment (so the
shared ingress can verify each Stalwart LMTP listener) and one client
certificate for the shared ingress (so every Stalwart listener can verify the
ingress). Private keys never leave the control-plane host / secret store.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Protocol

__all__ = [
    "IssuedCertificate",
    "MailCertificateAuthority",
]


@dataclass(frozen=True, slots=True)
class IssuedCertificate:
    """Absolute paths to a certificate and its private key."""

    certificate_path: str
    private_key_path: str


class MailCertificateAuthority(Protocol):
    def ca_certificate_path(self) -> str:
        """Return the path to the CA certificate used for both directions."""

    def ensure_server_certificate(
        self, *, environment_id: uuid.UUID, common_name: str
    ) -> IssuedCertificate:
        """Issue (or reuse) the LMTP server certificate for an environment."""

    def ensure_client_certificate(self, *, common_name: str) -> IssuedCertificate:
        """Issue (or reuse) the client certificate used by the ingress."""
