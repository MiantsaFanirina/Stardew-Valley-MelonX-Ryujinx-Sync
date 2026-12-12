"""TLS helpers: self-signed certificates for LAN/testing and inspection."""

from __future__ import annotations

import datetime as _dt
import ipaddress
import socket
from pathlib import Path

try:  # cryptography is a hard dependency, but keep a clean error message
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID
except ImportError:  # pragma: no cover
    x509 = None  # type: ignore


def local_addresses() -> list[str]:
    names = {"localhost", "127.0.0.1", "::1", socket.gethostname()}
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None):
            names.add(info[4][0])
    except OSError:
        pass
    names.add("127.0.0.1")
    return sorted(names)


def generate_self_signed(
    cert_path: str | Path,
    key_path: str | Path,
    hosts: list[str] | None = None,
    days: int = 825,
) -> None:
    if x509 is None:
        raise RuntimeError("the 'cryptography' package is required: pip install cryptography")
    cert_path, key_path = Path(cert_path), Path(key_path)
    cert_path.parent.mkdir(parents=True, exist_ok=True)
    hosts = hosts or local_addresses()

    key = ec.generate_private_key(ec.SECP256R1())
    subject = issuer = x509.Name(
        [
            x509.NameAttribute(NameOID.COMMON_NAME, hosts[0] if hosts else "stardewsync"),
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "StardewSync (local)"),
        ]
    )
    san: list[x509.GeneralName] = []
    for host in hosts:
        try:
            san.append(x509.IPAddress(ipaddress.ip_address(host)))
        except ValueError:
            san.append(x509.DNSName(host))
    now = _dt.datetime.now(_dt.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - _dt.timedelta(minutes=5))
        .not_valid_after(now + _dt.timedelta(days=days))
        .add_extension(x509.SubjectAlternativeName(san), critical=False)
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    key_path.write_bytes(
        key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    try:
        key_path.chmod(0o600)
    except OSError:
        pass


def describe_certificate(cert_path: str | Path) -> dict:
    if x509 is None:
        return {"error": "cryptography not installed"}
    data = Path(cert_path).read_bytes()
    cert = x509.load_pem_x509_certificate(data)
    try:
        sans = [
            str(entry.value)
            for entry in cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        ]
    except x509.ExtensionNotFound:
        sans = []
    return {
        "subject": cert.subject.rfc4514_string(),
        "not_before": cert.not_valid_before_utc.isoformat(),
        "not_after": cert.not_valid_after_utc.isoformat(),
        "sans": sans,
        "self_signed": cert.issuer == cert.subject,
    }
