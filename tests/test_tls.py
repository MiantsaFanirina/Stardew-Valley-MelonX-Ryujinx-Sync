"""TLS certificate generation for local testing."""

from __future__ import annotations

from pathlib import Path

from stardewsync.tls import describe_certificate, generate_self_signed


def test_self_signed_certificate_has_expected_sans(tmp_path: Path):
    cert = tmp_path / "cert.pem"
    key = tmp_path / "key.pem"
    generate_self_signed(cert, key, hosts=["localhost", "127.0.0.1", "example.test"])
    assert cert.is_file() and key.is_file()
    info = describe_certificate(cert)
    assert info["self_signed"] is True
    assert "127.0.0.1" in info["sans"]
    assert "example.test" in info["sans"]
    assert info["not_after"] > info["not_before"]
