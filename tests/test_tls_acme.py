"""TLS certificate generation and the ACME JWS primitives."""

from __future__ import annotations

import json
from pathlib import Path

from stardewsync.acme import AccountKey, b64url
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


def test_acme_account_key_is_stable_and_public_only(tmp_path: Path):
    path = tmp_path / "account.key"
    first = AccountKey(path)
    second = AccountKey(path)
    assert first.jwk() == second.jwk()
    assert first.thumbprint() == second.thumbprint()
    assert set(first.jwk()) == {"crv", "kty", "x", "y"}
    # The private scalar must never appear in the public JWK.
    assert "d" not in first.jwk()


def test_b64url_has_no_padding():
    assert b64url(b"hello") == "aGVsbG8"
    json.dumps({"ok": True})  # sanity: module side-effect free
