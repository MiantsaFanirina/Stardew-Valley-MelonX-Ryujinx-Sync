"""Poll Vercel for iPhone uploads and publish the PC's current save."""

from __future__ import annotations

import argparse
import ipaddress
import json
import logging
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .canonical import (
    MAX_CANONICAL_ARCHIVE_BYTES,
    build_canonical_archive_from_files,
    canonical_to_raw_archive,
    read_native_save_archive,
    validate_canonical_archive,
)

log = logging.getLogger("stardewsync.cloud_agent")

MAX_BUNDLE_BYTES = MAX_CANONICAL_ARCHIVE_BYTES
DEFAULT_CONFIG = Path("config/vercel-agent.json")


class HttpFailure(RuntimeError):
    def __init__(self, status: int) -> None:
        super().__init__(f"HTTP request failed with status {status}")
        self.status = status


@dataclass(frozen=True)
class AgentConfig:
    cloud_url: str
    local_url: str
    poll_seconds: int = 30


def _validate_base_url(value: Any, *, allow_loopback_http: bool = False) -> str:
    if not isinstance(value, str) or len(value) > 512:
        raise ValueError("server URL must be a string")
    parsed = urllib.parse.urlsplit(value)
    if parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.path not in ("", "/"):
        raise ValueError("server URL must not include credentials, a path, query, or fragment")
    if allow_loopback_http:
        try:
            is_loopback = parsed.hostname == "localhost" or ipaddress.ip_address(parsed.hostname or "").is_loopback
        except ValueError:
            is_loopback = False
        if parsed.scheme != "http" or not is_loopback:
            raise ValueError("local server URL must use HTTP on loopback")
    elif parsed.scheme != "https" or not parsed.hostname:
        raise ValueError("cloud server URL must use HTTPS")
    return value.rstrip("/")


def load_config(path: Path) -> AgentConfig:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot read Vercel agent configuration: {exc}") from exc
    if not isinstance(raw, dict):
        raise ValueError("Vercel agent configuration must be a JSON object")
    cloud_url = _validate_base_url(raw.get("cloud_url"))
    local_url = _validate_base_url(raw.get("local_url"), allow_loopback_http=True)
    poll_seconds = raw.get("poll_seconds", 30)
    if not isinstance(poll_seconds, int) or not 10 <= poll_seconds <= 3600:
        raise ValueError("poll_seconds must be between 10 and 3600")
    return AgentConfig(cloud_url, local_url, poll_seconds)


def _url(base: str, path: str) -> str:
    return f"{base}{path}"


def _read_response(response: Any, limit: int = MAX_BUNDLE_BYTES) -> bytes:
    data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError("response exceeds the configured archive size limit")
    return data


def request_json(
    url: str,
    *,
    method: str = "GET",
    body: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    request_headers = {"Accept": "application/json"}
    if body is not None:
        request_headers["Content-Type"] = "application/json"
    if headers:
        request_headers.update(headers)
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request = urllib.request.Request(url, data=data, headers=request_headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            payload = _read_response(response, 1024 * 1024)
    except urllib.error.HTTPError as exc:
        raise HttpFailure(exc.code) from None
    except urllib.error.URLError as exc:
        raise RuntimeError("network request failed") from exc
    try:
        result = json.loads(payload)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("server returned invalid JSON") from exc
    if not isinstance(result, dict):
        raise ValueError("server returned an unexpected JSON shape")
    return result


def request_bytes(url: str, *, method: str = "GET", data: bytes | None = None) -> bytes:
    headers: dict[str, str] = {}
    if data is not None:
        headers["Content-Type"] = "application/zip"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=90) as response:
            payload = _read_response(response)
    except urllib.error.HTTPError as exc:
        raise HttpFailure(exc.code) from None
    except urllib.error.URLError as exc:
        raise RuntimeError("archive transfer failed") from exc
    return payload


class VercelSyncAgent:
    def __init__(self, config: AgentConfig) -> None:
        self.config = config

    def _local_json(
        self,
        path: str,
        *,
        method: str = "GET",
        body: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        return request_json(
            _url(self.config.local_url, path),
            method=method,
            body=body,
            headers=headers,
        )

    def _cloud_json(
        self,
        path: str,
        *,
        method: str = "GET",
        body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return request_json(
            _url(self.config.cloud_url, path),
            method=method,
            body=body,
        )

    def _current(self, save_id: str) -> dict[str, Any] | None:
        path = "/api/v1/pc/current?" + urllib.parse.urlencode({"save_id": save_id})
        try:
            return self._cloud_json(path)
        except HttpFailure as exc:
            if exc.status == 404:
                return None
            raise

    def _local_save(self, save_id: str) -> dict[str, Any] | None:
        result = self._local_json("/api/v1/saves")
        for save in result.get("saves", []):
            if isinstance(save, dict) and save.get("save_id") == save_id:
                return save
        return None

    def publish_save(self, save_id: str) -> bool:
        status = self._local_json("/api/v1/status")
        if not status.get("pc_safe") or status.get("pending"):
            log.info("Waiting for the PC save to become safe before publishing")
            return False

        save = self._local_save(save_id)
        if not save or not isinstance(save.get("version"), str):
            return False
        version = save["version"]
        current = self._current(save_id)
        if current and current.get("version") == version:
            return False

        zip_path = "/api/v1/bundle/latest?" + urllib.parse.urlencode({"save_id": save_id})
        bundle = request_bytes(_url(self.config.local_url, zip_path))
        archive_save_id, files, archive_metadata = read_native_save_archive(bundle)
        if archive_save_id != save_id:
            raise ValueError("PC save archive identifier does not match the requested save")
        parent_version = current.get("version") if current else None
        if parent_version is not None and not isinstance(parent_version, str):
            raise ValueError("Vercel returned an invalid parent version")
        canonical_metadata = save.get("meta") if isinstance(save.get("meta"), dict) else archive_metadata
        canonical_metadata = dict(canonical_metadata)
        canonical_metadata["parent_version_id"] = parent_version
        canonical = build_canonical_archive_from_files(
            save_id,
            files,
            source_emulator="ryujinx",
            source_device="windows-pc",
            parent_version_id=parent_version,
            metadata=canonical_metadata,
        )
        if len(canonical) > MAX_BUNDLE_BYTES:
            raise ValueError("canonical PC save exceeds the Vercel upload limit")
        package = validate_canonical_archive(canonical)
        if package.version_id != version:
            raise ValueError("PC save version changed while preparing the canonical archive")

        upload = self._cloud_json(
            "/api/v1/pc/canonical-upload-url",
            method="POST",
            body={"save_id": save_id, "version": package.version_id},
        )
        request_bytes(upload["upload_url"], method="PUT", data=canonical)
        self._cloud_json(
            "/api/v1/pc/canonical-commit",
            method="POST",
            body={
                "save_id": save_id,
                "version": package.version_id,
                "metadata": canonical_metadata,
            },
        )
        log.info("Published PC save version %s", version[:12])
        return True

    def _process_upload(self, item: dict[str, Any]) -> None:
        upload_id = item.get("upload_id")
        source_save_id = item.get("source_save_id", item.get("save_id"))
        download_url = item.get("download_url")
        if not isinstance(upload_id, str) or not isinstance(download_url, str):
            raise ValueError("Vercel pending upload has an invalid shape")

        bundle = request_bytes(download_url)
        package = validate_canonical_archive(bundle)
        if isinstance(source_save_id, str) and source_save_id != package.save_id:
            self._mark_upload(item, "error", package.save_id, package.version_id)
            log.error("iPhone package save identifier does not match its upload record")
            return
        native_bundle = canonical_to_raw_archive(package)
        headers = {"Content-Type": "application/zip"}
        headers["X-Save-Id"] = package.save_id

        try:
            result = self._upload_local_bundle(native_bundle, headers)
        except HttpFailure as exc:
            if exc.status in {423, 425}:
                self._mark_upload(item, "queued", package.save_id, package.version_id)
                return
            if exc.status in {400, 409, 413, 422}:
                self._mark_upload(item, "error", package.save_id, package.version_id)
                return
            raise

        action = result.get("action")
        version = result.get("version") or result.get("download_version") or package.version_id
        save_id = result.get("save_id") or package.save_id
        if action == "uploaded" and result.get("pending") and not result.get("installed"):
            action = "queued"
        if action in {"queued", "wait"}:
            self._mark_upload(item, "queued", save_id, version)
            return
        if action not in {"uploaded", "noop", "download", "conflict"}:
            action = "error"
        if action != "conflict" and action != "error" and isinstance(save_id, str):
            self.publish_save(save_id)
        self._mark_upload(item, action, save_id, version)
        log.info("Processed iPhone upload %s with action %s", upload_id, action)

    def _upload_local_bundle(self, bundle: bytes, headers: dict[str, str]) -> dict[str, Any]:
        request = urllib.request.Request(
            _url(self.config.local_url, "/api/v1/bundle/sync"),
            data=bundle,
            headers={
                **headers,
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=90) as response:
                payload = _read_response(response, 1024 * 1024)
        except urllib.error.HTTPError as exc:
            raise HttpFailure(exc.code) from None
        except urllib.error.URLError as exc:
            raise RuntimeError("local sync request failed") from exc
        try:
            result = json.loads(payload)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("local sync server returned invalid JSON") from exc
        if not isinstance(result, dict):
            raise ValueError("local sync server returned an unexpected response")
        return result

    def _mark_upload(
        self,
        item: dict[str, Any],
        action: str,
        save_id: Any,
        version: Any,
    ) -> None:
        source_save_id = item.get("source_save_id", item.get("save_id"))
        self._cloud_json(
            "/api/v1/pc/complete",
            method="POST",
            body={
                "upload_id": item["upload_id"],
                "save_id": save_id if isinstance(save_id, str) else None,
                "source_save_id": source_save_id if isinstance(source_save_id, str) else None,
                "action": action,
                "version": version if isinstance(version, str) else None,
            },
        )

    def run_once(self) -> None:
        pending = self._cloud_json("/api/v1/pc/pending").get("pending", [])
        if not isinstance(pending, list):
            raise ValueError("Vercel pending response is invalid")
        for item in pending:
            if not isinstance(item, dict):
                raise ValueError("Vercel pending item is invalid")
            self._process_upload(item)

        self._process_acknowledgements()

        local_saves = self._local_json("/api/v1/saves")
        active = local_saves.get("active")
        if isinstance(active, str):
            self.publish_save(active)

    def _process_acknowledgements(self) -> None:
        pending = self._cloud_json("/api/v1/pc/acks").get("pending", [])
        if not isinstance(pending, list):
            raise ValueError("Vercel acknowledgement response is invalid")
        for item in pending:
            if (
                not isinstance(item, dict)
                or not isinstance(item.get("save_id"), str)
                or not isinstance(item.get("version"), str)
            ):
                raise ValueError("Vercel acknowledgement item is invalid")
            self._local_json(
                "/api/v1/sync/ack",
                method="POST",
                body={"save_id": item["save_id"], "version": item["version"]},
            )
            self._cloud_json(
                "/api/v1/pc/ack-complete",
                method="POST",
                body={"save_id": item["save_id"], "version": item["version"]},
            )

    def run(self, *, once: bool = False) -> None:
        while True:
            try:
                self.run_once()
            except Exception:
                log.exception("Cloud synchronization cycle failed")
                if once:
                    raise
            if once:
                return
            time.sleep(self.config.poll_seconds)


def main() -> int:
    parser = argparse.ArgumentParser(description="Bridge the local sync engine to Vercel Blob.")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--once", action="store_true", help="run one sync cycle and exit")
    parser.add_argument("--log-level", default="INFO")
    args = parser.parse_args()

    logging.basicConfig(
        level=getattr(logging, args.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    try:
        config = load_config(args.config)
        VercelSyncAgent(config).run(once=args.once)
    except (OSError, ValueError, RuntimeError) as exc:
        log.error("%s", exc)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
