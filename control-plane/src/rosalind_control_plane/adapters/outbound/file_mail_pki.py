"""Filesystem-backed internal mail certificate authority.

The control plane is the only issuer. It signs one server certificate per mail
environment (the LMTP listener) and one client certificate for the shared
Postfix ingress. The CA private key is written ``0600`` and never mounted into
any container.

Certificates are public and written ``0644``. Per-environment server keys and
the shared ingress client key are also ``0644`` because they are bind-mounted
read-only into unprivileged containers (the Stalwart pod and Postfix's LMTP
delivery agent) that must read them. On the host they remain unreachable by
other users: each lives inside a ``0700`` directory under the configured root.
"""

from __future__ import annotations

import ipaddress
import os
import re
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from rosalind_control_plane.application.ports.mail_pki import IssuedCertificate

__all__ = ["FileMailCertificateAuthority"]

_SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


class FileMailCertificateAuthority:
    def __init__(
        self,
        *,
        root: Path,
        valid_days: int = 365,
        renew_before_days: int = 30,
        key_size: int = 2048,
    ) -> None:
        self._root = root.resolve()
        self._valid_days = valid_days
        self._renew_before = timedelta(days=renew_before_days)
        self._key_size = key_size

    def ca_certificate_path(self) -> str:
        certificate_path, _ = self._ensure_ca()
        return str(certificate_path)

    def ensure_server_certificate(
        self, *, environment_id: uuid.UUID, common_name: str
    ) -> IssuedCertificate:
        return self._ensure_certificate(
            directory=self._root / "servers" / environment_id.hex,
            common_name=common_name,
            server_auth=True,
        )

    def ensure_client_certificate(self, *, common_name: str) -> IssuedCertificate:
        return self._ensure_certificate(
            directory=self._root / "clients",
            common_name=common_name,
            server_auth=False,
        )

    def ensure_service_certificate(
        self,
        *,
        common_name: str,
        dns_names: tuple[str, ...] = (),
        ip_addresses: tuple[str, ...] = (),
    ) -> IssuedCertificate:
        """Issue a server certificate with extra DNS/IP SANs.

        Used for shared service listeners (for example the internal JMAP
        gateway) that are reached by name and by loopback address.
        """
        return self._ensure_certificate(
            directory=self._root / "services" / common_name,
            common_name=common_name,
            server_auth=True,
            dns_names=dns_names,
            ip_addresses=ip_addresses,
        )

    def _ensure_certificate(
        self,
        *,
        directory: Path,
        common_name: str,
        server_auth: bool,
        dns_names: tuple[str, ...] = (),
        ip_addresses: tuple[str, ...] = (),
    ) -> IssuedCertificate:
        if not _SAFE_NAME.match(common_name):
            raise ValueError(f"invalid certificate common name {common_name!r}")
        certificate_path = directory / f"{common_name}.pem"
        key_path = directory / f"{common_name}-key.pem"

        ca_path, ca_key = self._ensure_ca()
        ca_certificate = self._load_certificate(ca_path)
        ca_key_id = self._key_identifier(ca_certificate)
        if self._is_current(certificate_path, ca_key_id):
            return IssuedCertificate(str(certificate_path), str(key_path))

        key = rsa.generate_private_key(public_exponent=65537, key_size=self._key_size)
        subject = x509.Name(
            [
                x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Rosalind"),
                x509.NameAttribute(NameOID.COMMON_NAME, common_name),
            ]
        )
        now = datetime.now(UTC)
        builder = (
            x509.CertificateBuilder()
            .subject_name(subject)
            .issuer_name(ca_certificate.subject)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=5))
            .not_valid_after(now + timedelta(days=self._valid_days))
            .add_extension(
                x509.BasicConstraints(ca=False, path_length=None), critical=True
            )
            .add_extension(
                x509.KeyUsage(
                    digital_signature=True,
                    content_commitment=False,
                    key_encipherment=True,
                    data_encipherment=False,
                    key_agreement=False,
                    key_cert_sign=False,
                    crl_sign=False,
                    encipher_only=False,
                    decipher_only=False,
                ),
                critical=True,
            )
            .add_extension(
                x509.SubjectAlternativeName(
                    self._subject_alternative_names(
                        common_name, dns_names, ip_addresses
                    )
                ),
                critical=False,
            )
            .add_extension(
                x509.ExtendedKeyUsage(
                    [
                        ExtendedKeyUsageOID.SERVER_AUTH
                        if server_auth
                        else ExtendedKeyUsageOID.CLIENT_AUTH
                    ]
                ),
                critical=False,
            )
            .add_extension(
                x509.SubjectKeyIdentifier.from_public_key(key.public_key()),
                critical=False,
            )
            .add_extension(
                x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()),
                critical=False,
            )
        )
        certificate = builder.sign(ca_key, hashes.SHA256())
        self._write_key(key_path, key, 0o644)
        self._write(
            certificate_path,
            certificate.public_bytes(serialization.Encoding.PEM),
            0o644,
        )
        return IssuedCertificate(str(certificate_path), str(key_path))

    def _ensure_ca(
        self,
    ) -> tuple[Path, rsa.RSAPrivateKey]:
        certificate_path = self._root / "ca.pem"
        key_path = self._root / "ca-key.pem"
        if certificate_path.exists() and key_path.exists():
            try:
                existing = self._load_certificate(certificate_path)
                existing.extensions.get_extension_for_class(x509.SubjectKeyIdentifier)
                return certificate_path, self._load_key(key_path)
            except ValueError, x509.ExtensionNotFound:
                pass

        key = rsa.generate_private_key(public_exponent=65537, key_size=4096)
        subject = x509.Name(
            [
                x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Rosalind"),
                x509.NameAttribute(NameOID.COMMON_NAME, "Rosalind Mail CA"),
            ]
        )
        now = datetime.now(UTC)
        certificate = (
            x509.CertificateBuilder()
            .subject_name(subject)
            .issuer_name(subject)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=5))
            .not_valid_after(now + timedelta(days=self._valid_days))
            .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
            .add_extension(
                x509.KeyUsage(
                    digital_signature=True,
                    content_commitment=False,
                    key_encipherment=False,
                    data_encipherment=False,
                    key_agreement=False,
                    key_cert_sign=True,
                    crl_sign=True,
                    encipher_only=False,
                    decipher_only=False,
                ),
                critical=True,
            )
            .add_extension(
                x509.SubjectKeyIdentifier.from_public_key(key.public_key()),
                critical=False,
            )
            .sign(key, hashes.SHA256())
        )
        self._write_key(key_path, key, 0o600)
        self._write(
            certificate_path,
            certificate.public_bytes(serialization.Encoding.PEM),
            0o644,
        )
        return certificate_path, key

    def _is_current(self, certificate_path: Path, ca_key_id: bytes) -> bool:
        if not certificate_path.exists():
            return False
        try:
            certificate = self._load_certificate(certificate_path)
            certificate.extensions.get_extension_for_class(x509.SubjectKeyIdentifier)
            authority = certificate.extensions.get_extension_for_class(
                x509.AuthorityKeyIdentifier
            ).value
        except ValueError, x509.ExtensionNotFound:
            return False
        if authority.key_identifier != ca_key_id:
            return False
        return certificate.not_valid_after_utc - self._renew_before > datetime.now(UTC)

    @staticmethod
    def _subject_alternative_names(
        common_name: str,
        dns_names: tuple[str, ...],
        ip_addresses: tuple[str, ...],
    ) -> list[x509.GeneralName]:
        names: list[x509.GeneralName] = [x509.DNSName(common_name)]
        for name in dns_names:
            if name != common_name:
                names.append(x509.DNSName(name))
        for address in ip_addresses:
            names.append(x509.IPAddress(ipaddress.ip_address(address)))
        return names

    @staticmethod
    def _key_identifier(certificate: x509.Certificate) -> bytes:
        return certificate.extensions.get_extension_for_class(
            x509.SubjectKeyIdentifier
        ).value.digest

    @staticmethod
    def _load_certificate(path: Path) -> x509.Certificate:
        return x509.load_pem_x509_certificate(path.read_bytes())

    @staticmethod
    def _load_key(path: Path) -> rsa.RSAPrivateKey:
        key = serialization.load_pem_private_key(path.read_bytes(), password=None)
        if not isinstance(key, rsa.RSAPrivateKey):
            raise ValueError(f"{path} does not contain an RSA private key")
        return key

    @staticmethod
    def _write_key(path: Path, key: rsa.RSAPrivateKey, mode: int) -> None:
        FileMailCertificateAuthority._write(
            path,
            key.private_bytes(
                encoding=serialization.Encoding.PEM,
                format=serialization.PrivateFormat.PKCS8,
                encryption_algorithm=serialization.NoEncryption(),
            ),
            mode,
        )

    @staticmethod
    def _write(path: Path, content: bytes, mode: int) -> None:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        temporary = path.with_suffix(path.suffix + ".tmp")
        temporary.write_bytes(content)
        os.chmod(temporary, mode)
        os.replace(temporary, path)
