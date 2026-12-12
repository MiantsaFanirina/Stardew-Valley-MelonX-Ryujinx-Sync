"""Device authentication and pairing.

* A device token is 32 random bytes, shown once to the client, stored only as
  a SHA-256 digest (a 256-bit random value cannot be brute forced).
* Pairing uses a short one-time code that expires after ``pairing_code_ttl``.
* No password or secret is ever hardcoded.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
import time
import uuid
from dataclasses import dataclass

from .config import Settings
from .db import Database, Device

log = logging.getLogger(__name__)


def new_token() -> str:
    return secrets.token_urlsafe(32)


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def digest_equal(a: str, b: str) -> bool:
    return hmac.compare_digest(a, b)


@dataclass
class IssuedDevice:
    device: Device
    token: str


class AuthService:
    def __init__(self, db: Database, settings: Settings) -> None:
        self.db = db
        self.settings = settings

    # -- pairing ---------------------------------------------------------
    def create_pairing_code(self) -> tuple[str, float]:
        self.db.expire_pairing_codes()
        code = f"{secrets.randbelow(10**6):06d}"
        expires = self.db.create_pairing_code(code, self.settings.auth.pairing_code_ttl_seconds)
        log.info("pairing code issued, valid for %ds", self.settings.auth.pairing_code_ttl_seconds)
        return code, expires

    def claim_pairing_code(self, code: str, name: str, platform: str) -> IssuedDevice | None:
        if not code or not code.isdigit() or len(code) != 6:
            return None
        device_id = f"dev_{uuid.uuid4().hex[:16]}"
        if not self.db.consume_pairing_code(code, device_id):
            return None
        return self._issue(device_id, name, platform)

    # -- devices ---------------------------------------------------------
    def create_device(self, name: str, platform: str) -> IssuedDevice:
        device_id = f"dev_{uuid.uuid4().hex[:16]}"
        return self._issue(device_id, name, platform)

    def _issue(self, device_id: str, name: str, platform: str) -> IssuedDevice:
        token = new_token()
        name = (name or "device").strip()[:80]
        platform = (platform or "unknown").strip()[:40]
        device = self.db.add_device(device_id, name, platform, token_digest(token))
        log.info("paired device %s (%s, %s)", device_id, name, platform)
        return IssuedDevice(device=device, token=token)

    def authenticate(self, token: str) -> Device | None:
        if not token:
            return None
        candidate = token_digest(token)
        device = self.db.device_by_token_hash(candidate)
        if device is None:
            return None
        if not digest_equal(candidate, device.token_hash):
            return None
        if device.revoked:
            return None
        ttl_days = self.settings.auth.token_ttl_days
        if ttl_days and device.created_at + ttl_days * 86400 < time.time():
            return None
        return device

    def rotate_token(self, device_id: str) -> str | None:
        device = self.db.get_device(device_id)
        if device is None:
            return None
        token = new_token()
        self.db.execute(
            "UPDATE devices SET token_hash=? WHERE device_id=?", (token_digest(token), device_id)
        )
        return token

    def revoke(self, device_id: str) -> None:
        self.db.revoke_device(device_id)
        log.warning("device %s revoked", device_id)
