"""A small ACME (RFC 8555) client for Let's Encrypt HTTP-01 certificates.

This lets the PC obtain a *valid, publicly trusted* TLS certificate for a
hostname that points at its public IPv4 address (for example the free
wildcard-DNS host such as ``sync.example.net``) without any tunnel, relay, VPS
or cloud account.  Requirements: a public IPv4 address with inbound TCP port
80 and 443, and a DNS name resolving to it.

Only the HTTP-01 challenge is implemented, which is the right fit for a
single host with a public IP.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.x509.oid import NameOID

log = logging.getLogger(__name__)

LE_PRODUCTION = "https://acme-v02.api.letsencrypt.org/directory"
LE_STAGING = "https://acme-staging-v02.api.letsencrypt.org/directory"


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


class AcmeError(RuntimeError):
    pass


class AccountKey:
    def __init__(self, path: Path) -> None:
        self.path = path
        if path.exists():
            self.key = serialization.load_pem_private_key(path.read_bytes(), password=None)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            self.key = ec.generate_private_key(ec.SECP256R1())
            path.write_bytes(
                self.key.private_bytes(
                    serialization.Encoding.PEM,
                    serialization.PrivateFormat.PKCS8,
                    serialization.NoEncryption(),
                )
            )
            try:
                path.chmod(0o600)
            except OSError:
                pass

    def jwk(self) -> dict[str, str]:
        public = self.key.public_key().public_numbers()
        return {
            "crv": "P-256",
            "kty": "EC",
            "x": b64url(public.x.to_bytes(32, "big")),
            "y": b64url(public.y.to_bytes(32, "big")),
        }

    def thumbprint(self) -> str:
        jwk = self.jwk()
        canonical = json.dumps(
            {"crv": jwk["crv"], "kty": jwk["kty"], "x": jwk["x"], "y": jwk["y"]},
            separators=(",", ":"),
            sort_keys=True,
        ).encode()
        return b64url(hashlib.sha256(canonical).digest())

    def sign(self, payload: bytes) -> bytes:
        der = self.key.sign(payload, ec.ECDSA(hashes.SHA256()))
        r, s = decode_dss_signature(der)
        return r.to_bytes(32, "big") + s.to_bytes(32, "big")


class ChallengeServer:
    """Temporary HTTP server on port 80 that only serves ACME tokens."""

    def __init__(self, webroot: Path, port: int = 80, host: str = "0.0.0.0") -> None:
        self.webroot = webroot
        self.port = port
        self.host = host
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        webroot = self.webroot

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                prefix = "/.well-known/acme-challenge/"
                if not self.path.startswith(prefix):
                    self.send_error(404)
                    return
                token = os.path.basename(self.path[len(prefix):])
                candidate = (webroot / token)
                if not token or not candidate.is_file():
                    self.send_error(404)
                    return
                body = candidate.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/plain")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, fmt, *args):  # noqa: A003
                log.debug("acme-http: " + fmt, *args)

        try:
            self._server = ThreadingHTTPServer((self.host, self.port), Handler)
        except OSError as exc:
            raise AcmeError(
                f"cannot listen on port {self.port}: {exc}. Port 80 must be free and allowed "
                "through the firewall for HTTP-01 validation."
            ) from exc
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        if self._server:
            self._server.shutdown()
            self._server.server_close()
            self._server = None


class AcmeClient:
    def __init__(
        self,
        directory_url: str = LE_PRODUCTION,
        account_key_path: str | Path = "config/tls/account.key",
        email: str | None = None,
        timeout: float = 30.0,
    ) -> None:
        self.directory_url = directory_url
        self.account = AccountKey(Path(account_key_path))
        self.email = email
        self.timeout = timeout
        self._directory: dict[str, Any] | None = None
        self._kid: str | None = None
        self._nonce: str | None = None

    # -- low level -------------------------------------------------------
    def _http(self, url: str, body: bytes | None = None, headers: dict[str, str] | None = None, method: str | None = None):
        req = urllib.request.Request(url, data=body, method=method or ("POST" if body is not None else "GET"))
        for key, value in (headers or {}).items():
            req.add_header(key, value)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                nonce = resp.headers.get("Replay-Nonce")
                if nonce:
                    self._nonce = nonce
                return resp.status, dict(resp.headers), resp.read()
        except urllib.error.HTTPError as exc:
            nonce = exc.headers.get("Replay-Nonce")
            if nonce:
                self._nonce = nonce
            detail = exc.read().decode("utf-8", "replace")
            raise AcmeError(f"ACME {exc.code} for {url}: {detail}") from exc

    def directory(self) -> dict[str, Any]:
        if self._directory is None:
            _, _, body = self._http(self.directory_url)
            self._directory = json.loads(body)
        return self._directory

    def _new_nonce(self) -> str:
        if self._nonce:
            nonce, self._nonce = self._nonce, None
            return nonce
        _, headers, _ = self._http(self.directory()["newNonce"], method="HEAD")
        nonce = headers.get("Replay-Nonce")
        if not nonce:
            raise AcmeError("ACME server did not return a nonce")
        return nonce

    def _jws(self, url: str, payload: dict[str, Any] | None, use_jwk: bool = False) -> tuple[int, dict[str, str], bytes]:
        protected: dict[str, Any] = {"alg": "ES256", "nonce": self._new_nonce(), "url": url}
        if use_jwk or not self._kid:
            protected["jwk"] = self.account.jwk()
        else:
            protected["kid"] = self._kid
        protected_b64 = b64url(json.dumps(protected, separators=(",", ":")).encode())
        payload_b64 = "" if payload is None else b64url(json.dumps(payload, separators=(",", ":")).encode())
        signature = self.account.sign(f"{protected_b64}.{payload_b64}".encode())
        body = json.dumps(
            {"protected": protected_b64, "payload": payload_b64, "signature": b64url(signature)},
            separators=(",", ":"),
        ).encode()
        return self._http(url, body, {"Content-Type": "application/jose+json"})

    # -- account ---------------------------------------------------------
    def register(self) -> str:
        if self._kid:
            return self._kid
        payload: dict[str, Any] = {"termsOfServiceAgreed": True}
        if self.email:
            payload["contact"] = [f"mailto:{self.email}"]
        _, headers, _ = self._jws(self.directory()["newAccount"], payload, use_jwk=True)
        kid = headers.get("Location")
        if not kid:
            raise AcmeError("ACME account creation did not return a Location")
        self._kid = kid
        return kid

    # -- issuance --------------------------------------------------------
    def issue(
        self,
        domain: str,
        cert_path: str | Path,
        key_path: str | Path,
        challenge_dir: str | Path,
        challenge_port: int = 80,
    ) -> dict[str, Any]:
        cert_path, key_path = Path(cert_path), Path(key_path)
        challenge_dir = Path(challenge_dir)
        challenge_dir.mkdir(parents=True, exist_ok=True)

        self.register()
        _, order_headers, body = self._jws(
            self.directory()["newOrder"], {"identifiers": [{"type": "dns", "value": domain}]}
        )
        order = json.loads(body)
        order_url = order_headers.get("Location")
        if not order_url:
            raise AcmeError("ACME server did not return an order URL")
        server = ChallengeServer(challenge_dir, port=challenge_port)
        server.start()
        try:
            for authz_url in order["authorizations"]:
                _, _, authz_body = self._jws(authz_url, None)
                authz = json.loads(authz_body)
                if authz.get("status") == "valid":
                    continue
                challenge = next(c for c in authz["challenges"] if c["type"] == "http-01")
                token = challenge["token"]
                key_auth = f"{token}.{self.account.thumbprint()}"
                (challenge_dir / token).write_text(key_auth, encoding="utf-8")
                self._jws(challenge["url"], {})
                deadline = time.time() + 180
                while time.time() < deadline:
                    time.sleep(3)
                    _, _, poll_body = self._jws(authz_url, None)
                    status = json.loads(poll_body).get("status")
                    if status == "valid":
                        break
                    if status == "invalid":
                        raise AcmeError(f"HTTP-01 validation failed for {domain}")
                else:
                    raise AcmeError("timed out waiting for HTTP-01 validation")
                (challenge_dir / token).unlink(missing_ok=True)
        finally:
            server.stop()

        key = ec.generate_private_key(ec.SECP256R1())
        csr = (
            x509.CertificateSigningRequestBuilder()
            .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, domain)]))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(domain)]), critical=False)
            .sign(key, hashes.SHA256())
        )
        _, _, body = self._jws(
            order_url,
            {"csr": b64url(csr.public_bytes(serialization.Encoding.DER))},
        )
        order = json.loads(body)
        deadline = time.time() + 180
        certificate_url = None
        while time.time() < deadline:
            if order.get("status") == "valid" and order.get("certificate"):
                certificate_url = order["certificate"]
                break
            if order.get("status") == "invalid":
                raise AcmeError("ACME order became invalid")
            time.sleep(3)
            _, _, body = self._jws(order_url, None)
            order = json.loads(body)
        if not certificate_url:
            raise AcmeError("timed out waiting for the certificate")

        _, _, pem = self._jws(certificate_url, None)
        cert_path.parent.mkdir(parents=True, exist_ok=True)
        cert_path.write_bytes(pem)
        key_path.write_bytes(
            key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            )
        )
        try:
            key_path.chmod(0o600)
        except OSError:
            pass
        return {"domain": domain, "cert": str(cert_path), "key": str(key_path)}
