from __future__ import annotations

import uuid
from pathlib import Path

from cryptography import x509
from cryptography.x509.oid import ExtendedKeyUsageOID

from rosalind_control_plane.adapters.outbound.file_mail_pki import (
    FileMailCertificateAuthority,
)


def test_ca_and_certificates_are_issued_and_reused(tmp_path: Path) -> None:
    ca = FileMailCertificateAuthority(root=tmp_path / "pki")
    ca_path = Path(ca.ca_certificate_path())
    assert ca_path.exists()

    environment_id = uuid.uuid4()
    server = ca.ensure_server_certificate(
        environment_id=environment_id, common_name="rosalind-mail-abc"
    )
    client = ca.ensure_client_certificate(common_name="postfix-ingress")

    assert Path(server.certificate_path).exists()
    assert Path(server.private_key_path).exists()
    assert Path(client.certificate_path).exists()
    # Server/client material is read by unprivileged containers, so it is
    # world-readable (protected on the host by its 0700 parent directory).
    assert Path(server.private_key_path).stat().st_mode & 0o777 == 0o644
    assert Path(server.certificate_path).stat().st_mode & 0o777 == 0o644
    assert Path(client.private_key_path).stat().st_mode & 0o777 == 0o644
    assert Path(client.certificate_path).stat().st_mode & 0o777 == 0o644
    assert Path(ca_path).stat().st_mode & 0o777 == 0o644
    # The CA private key never leaves the control plane.
    assert (ca_path.parent / "ca-key.pem").stat().st_mode & 0o777 == 0o600

    again = ca.ensure_server_certificate(
        environment_id=environment_id, common_name="rosalind-mail-abc"
    )
    assert again == server

    server_certificate = x509.load_pem_x509_certificate(
        Path(server.certificate_path).read_bytes()
    )
    sans = server_certificate.extensions.get_extension_for_class(
        x509.SubjectAlternativeName
    ).value
    assert "rosalind-mail-abc" in sans.get_values_for_type(x509.DNSName)
    server_eku = server_certificate.extensions.get_extension_for_class(
        x509.ExtendedKeyUsage
    ).value
    assert ExtendedKeyUsageOID.SERVER_AUTH in server_eku

    ca_certificate = x509.load_pem_x509_certificate(ca_path.read_bytes())
    ca_ski = ca_certificate.extensions.get_extension_for_class(
        x509.SubjectKeyIdentifier
    ).value
    server_aki = server_certificate.extensions.get_extension_for_class(
        x509.AuthorityKeyIdentifier
    ).value
    assert server_aki.key_identifier == ca_ski.digest
    assert server_certificate.extensions.get_extension_for_class(
        x509.SubjectKeyIdentifier
    )

    client_certificate = x509.load_pem_x509_certificate(
        Path(client.certificate_path).read_bytes()
    )
    client_eku = client_certificate.extensions.get_extension_for_class(
        x509.ExtendedKeyUsage
    ).value
    assert ExtendedKeyUsageOID.CLIENT_AUTH in client_eku


def test_service_certificate_includes_dns_and_ip_sans(tmp_path: Path) -> None:
    ca = FileMailCertificateAuthority(root=tmp_path / "pki")
    issued = ca.ensure_service_certificate(
        common_name="jmap-internal",
        dns_names=("jmap-gateway", "localhost"),
        ip_addresses=("127.0.0.1",),
    )
    certificate = x509.load_pem_x509_certificate(
        Path(issued.certificate_path).read_bytes()
    )
    sans = certificate.extensions.get_extension_for_class(
        x509.SubjectAlternativeName
    ).value
    dns = set(sans.get_values_for_type(x509.DNSName))
    assert {"jmap-internal", "jmap-gateway", "localhost"} <= dns
    addresses = {str(value) for value in sans.get_values_for_type(x509.IPAddress)}
    assert "127.0.0.1" in addresses
    eku = certificate.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
    assert ExtendedKeyUsageOID.SERVER_AUTH in eku
