"""The synchronization engine.

Core rules
----------
* A save is identified by its farm folder name (``<FarmName>_<uniqueId>``).
* A version is the SHA-256 of the sorted ``(path, sha256, size)`` list, so it
  is content addressed and stable across devices.
* When only one side changed since the last agreed version, that change is
  transferred (it represents new play).
* When both sides changed independently, the save with the newest *in-game*
  progress wins (``conflict_policy = "newest"``); with ``"preserve"`` the
  server refuses to choose.  Either way both versions are preserved.
* The live PC folder is never written while Ryujinx is running or still
  writing; installs are queued instead.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from .backup import BackupManager, GameRunningError, SaveInstaller
from .config import Settings
from .db import Database
from .discovery import DiscoveredSave, discover_saves, pc_save_target, select_active
from .fsutil import human_size
from .gameguard import GameGuard
from .savefiles import (
    InvalidSaveError,
    Manifest,
    build_manifest,
    rank_key,
    validate_save_dir,
)
from .store import VersionStore

log = logging.getLogger(__name__)


class PlanError(RuntimeError):
    pass


# Sentinel written into ``sync_state`` to tell a device "the conflict was
# resolved on the PC side, download the PC save next time".
FORCE_DOWNLOAD = "__force_download__"


@dataclass
class PcState:
    save: DiscoveredSave | None
    manifest: Manifest | None
    safe: bool
    reason: str
    path: str | None


class SyncEngine:
    def __init__(
        self,
        settings: Settings,
        db: Database,
        store: VersionStore,
        backups: BackupManager,
        guard: GameGuard,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.settings = settings
        self.db = db
        self.store = store
        self.backups = backups
        self.guard = guard
        self.installer = SaveInstaller(settings, backups, guard)
        self._clock = clock
        self._locks: dict[str, threading.Lock] = {}
        self._locks_guard = threading.Lock()

    # -- helpers ---------------------------------------------------------
    def _lock(self, save_id: str) -> threading.Lock:
        with self._locks_guard:
            self._locks.setdefault(save_id, threading.Lock())
            return self._locks[save_id]

    def pc_state(self, save_id: str | None = None, allow_unsafe_read: bool = False) -> PcState:
        save = select_active(self.settings, discover_saves(self.settings, save_id=save_id))
        if save is None:
            return PcState(None, None, True, "no PC save found", None)
        status = self.guard.status(save.path)
        # Running Ryujinx is fine for reading; an in-flight write is not.
        readable = not (status.recently_written or status.locked_files)
        if not readable and not allow_unsafe_read:
            return PcState(save, None, status.safe, status.reason, str(save.path))
        try:
            manifest = build_manifest(save.path, save.save_id)
        except OSError as exc:
            return PcState(save, None, False, f"cannot read save: {exc}", str(save.path))
        return PcState(save, manifest, status.safe, status.reason, str(save.path))

    def refresh_pc_version(self, save_id: str) -> dict[str, Any] | None:
        """Record the current PC save as a version if it is new."""
        if any(row["save_id"] == save_id for row in self.db.list_pending(status="queued")):
            return self.db.latest_version(save_id)
        state = self.pc_state(save_id)
        if state.save is None or state.manifest is None:
            return None
        return self._record_pc_version(state.save)

    def _record_pc_version(self, save: DiscoveredSave) -> dict[str, Any]:
        manifest = save.manifest
        latest = self.db.latest_version(save.save_id)
        if latest and latest["version_id"] == manifest.version_id:
            return latest
        self.store.commit(save.path, manifest)
        self.db.upsert_save(
            save.save_id,
            manifest.meta.farm_name,
            manifest.meta.player_name,
            manifest.meta.game_version,
        )
        self.db.add_version(
            version_id=manifest.version_id,
            save_id=save.save_id,
            device_id="pc",
            file_count=len(manifest.files),
            total_size=manifest.total_size,
            rank_key=json.dumps(rank_key(manifest.meta)),
            manifest_json=json.dumps(manifest.to_dict()),
            path=str(self.store.dir_for(save.save_id, manifest.version_id)),
        )
        self.db.add_history(
            "pc-save-detected",
            "ok",
            save_id=save.save_id,
            device_id="pc",
            to_version=manifest.version_id,
            detail=manifest.meta.to_dict(),
        )
        log.info(
            "PC save %s changed -> version %s (%s)",
            save.save_id,
            manifest.version_id[:12],
            human_size(manifest.total_size),
        )
        return self.db.latest_version(save.save_id)

    # -- plan ------------------------------------------------------------
    def plan(self, device_id: str, manifest: Manifest, device_name: str = "") -> dict[str, Any]:
        save_id = manifest.save_id
        with self._lock(save_id):
            self.refresh_pc_version(save_id)
            self.apply_pending(save_id=save_id)
            pc = self.pc_state(save_id)
            to_upload = self._upload_precheck(device_id, manifest)

        latest = self.db.latest_version(save_id)
        baseline = self.db.get_sync_state(save_id, device_id)
        base_version = baseline["version_id"] if baseline else None
        server_version = latest["version_id"] if latest else None
        pc_version = pc.manifest.version_id if pc.manifest else None

        response: dict[str, Any] = {
            "save_id": save_id,
            "server_time": self._clock(),
            "device_id": device_id,
            "baseline": base_version,
            "remote": {
                "version": manifest.version_id,
                "meta": manifest.meta.to_dict(),
                "rank": rank_key(manifest.meta),
                "file_count": len(manifest.files),
                "total_size": manifest.total_size,
            },
            "pc": (
                {
                    "version": pc_version,
                    "meta": pc.manifest.meta.to_dict(),
                    "rank": rank_key(pc.manifest.meta),
                    "safe": pc.safe,
                    "path": pc.path,
                }
                if pc.manifest
                else {
                    "version": None,
                    "safe": pc.safe,
                    "reason": pc.reason,
                    "path": pc.path,
                }
            ),
            "pending_install": self._pending_for(save_id),
        }
        long_upload = self._upload_session(
            device_id,
            manifest,
            mode="sync",
            existing=to_upload,
            expected_pc_version=server_version,
        )
        response["upload"] = long_upload

        if server_version is None and pc_version is None:
            if pc.save is not None:
                response.update(action="wait", reason=pc.reason or "the PC save is busy")
                return response
            response.update(action="upload", reason="first synchronization: seed the PC from this device")
            return response

        if pc_version is None and server_version is not None:
            response.update(action="wait", reason=pc.reason or "the PC save is not readable right now")
            return response

        if not pc.safe and pc_version is None:
            response.update(action="wait", reason=pc.reason or "PC save is busy")
            return response

        if server_version is None:
            response.update(action="upload", reason="PC has no stored version yet")
            return response

        # A device that was told to prefer the PC save must download it before
        # anything else, otherwise it would immediately re-upload its copy.
        if base_version == FORCE_DOWNLOAD:
            response.update(
                action="download",
                reason="the conflict was resolved in favour of the PC save",
                download=self._download_payload(save_id, server_version),
            )
            return response

        if response["pending_install"]:
            response.update(
                action="wait",
                reason="a newer save is waiting for Ryujinx to close before it is installed",
            )
            return response

        open_conflict = self.db.find_open_conflict(save_id)
        if open_conflict is not None:
            response.update(
                action="conflict",
                reason="an unresolved conflict exists; choose a winner in the PC dashboard",
                conflict={
                    "id": open_conflict["id"],
                    "pc_version": open_conflict["pc_version"],
                    "remote_version": open_conflict["remote_version"],
                },
            )
            return response

        if manifest.version_id == server_version and pc_version == server_version:
            self.db.set_sync_state(save_id, device_id, server_version)
            response.update(action="noop", reason="both devices already hold the same save")
            self.db.add_history("plan", "noop", save_id=save_id, device_id=device_id, to_version=server_version)
            return response

        remote_changed = base_version is None or manifest.version_id != base_version
        pc_changed = base_version is None or server_version != base_version

        if remote_changed and not pc_changed:
            response.update(action="upload", reason="this device has new progress")
            return response

        if pc_changed and not remote_changed:
            response.update(
                action="download",
                reason="the PC has new progress",
                download=self._download_payload(save_id, server_version),
            )
            return response

        # Both sides moved (or first contact with different saves).
        remote_rank = rank_key(manifest.meta)
        pc_rank = rank_key(pc.manifest.meta) if pc.manifest else [0] * len(remote_rank)
        detail = {
            "remote_rank": remote_rank,
            "pc_rank": pc_rank,
            "remote_meta": manifest.meta.to_dict(),
            "pc_meta": pc.manifest.meta.to_dict() if pc.manifest else None,
        }

        if self.settings.sync.conflict_policy == "preserve":
            conflict_id = self.db.add_conflict(
                save_id, server_version, manifest.version_id, device_id, detail
            )
            self.db.add_history(
                "conflict", "open", save_id=save_id, device_id=device_id,
                from_version=server_version, to_version=manifest.version_id, detail=detail,
            )
            response.update(
                action="conflict",
                reason="both devices changed since the last sync; both copies have been preserved",
                conflict={"id": conflict_id, "pc_version": server_version, "remote_version": manifest.version_id, **detail},
                upload=self._upload_session(
                    device_id, manifest, mode="preserve", existing=None,
                    expected_pc_version=server_version,
                ),
            )
            return response

        if remote_rank == pc_rank:
            conflict_id = self.db.add_conflict(
                save_id, server_version, manifest.version_id, device_id, detail
            )
            self.db.add_history(
                "conflict", "open", save_id=save_id, device_id=device_id,
                from_version=server_version, to_version=manifest.version_id, detail=detail,
            )
            response.update(
                action="conflict",
                reason="both devices changed and neither save is clearly newer; manual choice required",
                conflict={"id": conflict_id, "pc_version": server_version, "remote_version": manifest.version_id, **detail},
                upload=self._upload_session(
                    device_id, manifest, mode="preserve", existing=None,
                    expected_pc_version=server_version,
                ),
            )
            return response

        if remote_rank > pc_rank:
            conflict_id = self.db.add_conflict(
                save_id, server_version, manifest.version_id, device_id, detail,
                resolution="auto:newest-remote",
            )
            self.db.add_history(
                "conflict", "auto-resolved-remote", save_id=save_id, device_id=device_id,
                from_version=server_version, to_version=manifest.version_id, detail=detail,
            )
            response.update(
                action="upload",
                reason="both devices changed; this save has newer in-game progress",
                auto_conflict={"id": conflict_id, "resolved": "remote", "pc_version": server_version},
            )
            return response

        conflict_id = self.db.add_conflict(
            save_id, server_version, manifest.version_id, device_id, detail,
            resolution="auto:newest-pc",
        )
        self.db.add_history(
            "conflict", "auto-resolved-pc", save_id=save_id, device_id=device_id,
            from_version=server_version, to_version=manifest.version_id, detail=detail,
        )
        response.update(
            action="download",
            reason="both devices changed; the PC save has newer in-game progress",
            auto_conflict={"id": conflict_id, "resolved": "pc", "remote_version": manifest.version_id},
            download=self._download_payload(save_id, server_version),
        )
        return response

    # -- upload sessions --------------------------------------------------
    def _upload_precheck(self, device_id: str, manifest: Manifest) -> dict[str, Any] | None:
        for row in self.db.query(
            "SELECT * FROM uploads WHERE device_id=? AND save_id=? AND status='open' ORDER BY created_at DESC",
            (device_id, manifest.save_id),
        ):
            expected = json.loads(row["expected_json"])
            if expected.get("version") == manifest.version_id:
                return row
        return None

    def _staging_files(self, upload_id: str) -> dict[str, dict[str, Any]]:
        from .fsutil import sha256_file

        directory = self.settings.paths.data / "staging" / upload_id
        found: dict[str, dict[str, Any]] = {}
        if not directory.is_dir():
            return found
        for path in directory.rglob("*"):
            if path.is_file() and not path.name.startswith("."):
                rel = path.relative_to(directory).as_posix()
                found[rel] = {"sha256": sha256_file(path), "size": path.stat().st_size}
        return found

    def _missing(self, upload_id: str, manifest: Manifest) -> list[dict[str, Any]]:
        existing = self._staging_files(upload_id)
        missing = []
        for rel in sorted(manifest.files):
            entry = manifest.files[rel]
            have = existing.get(rel)
            if have and have["sha256"] == entry.sha256 and have["size"] == entry.size:
                continue
            missing.append(entry.to_dict())
        return missing

    def _upload_session(
        self,
        device_id: str,
        manifest: Manifest,
        mode: str,
        existing: dict[str, Any] | None,
        expected_pc_version: str | None,
    ) -> dict[str, Any]:
        upload_id = existing["upload_id"] if existing else f"up_{int(self._clock() * 1000)}_{device_id[-6:]}"
        if existing:
            previous = json.loads(existing["expected_json"])
            expected_pc_version = previous.get("pc_version", expected_pc_version)
        expected = {
            "version": manifest.version_id,
            "mode": mode,
            "pc_version": expected_pc_version,
            "files": [manifest.files[k].to_dict() for k in sorted(manifest.files)],
            "meta": manifest.meta.to_dict(),
        }
        staging_path = self.settings.paths.data / "staging" / upload_id
        staging_path.mkdir(parents=True, exist_ok=True)
        self.db.save_upload(
            upload_id, device_id, manifest.save_id, json.dumps(expected), str(staging_path)
        )
        missing = self._missing(upload_id, manifest)
        return {
            "upload_id": upload_id,
            "version": manifest.version_id,
            "mode": mode,
            "missing": missing,
            "missing_count": len(missing),
            "uploaded_count": len(manifest.files) - len(missing),
            "file_count": len(manifest.files),
            "total_size": manifest.total_size,
            "url": f"/api/v1/sync/upload/{upload_id}/file",
            "complete_url": f"/api/v1/sync/upload/{upload_id}/complete",
        }

    def begin_upload(self, device_id: str, manifest: Manifest, mode: str = "sync") -> dict[str, Any]:
        with self._lock(manifest.save_id):
            self.refresh_pc_version(manifest.save_id)
            latest = self.db.latest_version(manifest.save_id)
            existing = self._upload_precheck(device_id, manifest)
            session = self._upload_session(
                device_id,
                manifest,
                mode=mode,
                existing=existing,
                expected_pc_version=latest["version_id"] if latest else None,
            )
            self.db.add_history(
                "upload-begin", "open", save_id=manifest.save_id, device_id=device_id,
                to_version=manifest.version_id,
                detail={"missing": session["missing_count"], "files": session["file_count"]},
            )
            return session

    def store_upload_file(
        self, device_id: str, upload_id: str, relpath: str, data: bytes, expected_sha: str | None
    ) -> dict[str, Any]:
        from .fsutil import atomic_write_bytes, safe_join, sha256_bytes

        row = self.db.get_upload(upload_id)
        if row is None or row["device_id"] != device_id:
            raise PlanError("unknown upload session")
        if row["status"] != "open":
            raise PlanError("upload session is closed")
        expected = json.loads(row["expected_json"])
        if relpath not in {f["path"] for f in expected["files"]}:
            raise PlanError(f"{relpath} is not part of this save")
        if len(data) > self.settings.server.max_upload_mb * 1024 * 1024:
            raise PlanError("file exceeds the configured upload limit")
        digest = sha256_bytes(data)
        if expected_sha and expected_sha.lower() != digest:
            raise PlanError(f"checksum mismatch for {relpath}")
        try:
            target = safe_join(row["path"], relpath)
        except ValueError as exc:
            raise PlanError(f"unsafe path {relpath!r}") from exc
        atomic_write_bytes(target, data)
        self.db.save_upload(
            upload_id, device_id, row["save_id"], row["expected_json"], row["path"]
        )
        return {"path": relpath, "sha256": digest, "size": len(data)}

    def complete_upload(self, device_id: str, upload_id: str) -> dict[str, Any]:
        row = self.db.get_upload(upload_id)
        if row is None or row["device_id"] != device_id:
            raise PlanError("unknown upload session")
        if row["status"] != "open":
            raise PlanError("upload already completed")
        expected = json.loads(row["expected_json"])
        save_id = row["save_id"]
        staging = Path(row["path"])

        with self._lock(save_id):
            self.refresh_pc_version(save_id)
            previous = self.db.latest_version(save_id)
            current_pc_version = previous["version_id"] if previous else None
            stale = expected.get("pc_version") != current_pc_version
            missing = self._missing(upload_id, Manifest.from_dict({"version": "x", "save_id": save_id, "files": expected["files"], "meta": expected.get("meta", {})}))
            if missing:
                raise PlanError(f"upload incomplete: {len(missing)} file(s) missing")
            validation = validate_save_dir(staging, save_id, self.settings.server.max_upload_mb)
            if not validation.ok:
                raise InvalidSaveError("; ".join(validation.errors))
            manifest = build_manifest(staging, save_id)
            if manifest.version_id != expected["version"]:
                raise PlanError(
                    f"uploaded content hash {manifest.version_id[:12]} does not match declared {expected['version'][:12]}"
                )

            preserve = expected.get("mode") == "preserve" or stale
            # A preserved (losing/conflicting) upload is stored *below* the
            # canonical version so it never silently becomes the live save.
            created_at = (
                (previous["created_at"] - 0.001) if (preserve and previous) else None
            )
            self.store.commit(staging, manifest, move=True)
            self.db.upsert_save(
                save_id, manifest.meta.farm_name, manifest.meta.player_name, manifest.meta.game_version
            )
            self.db.add_version(
                version_id=manifest.version_id,
                save_id=save_id,
                device_id=device_id,
                file_count=len(manifest.files),
                total_size=manifest.total_size,
                rank_key=json.dumps(rank_key(manifest.meta)),
                manifest_json=json.dumps(manifest.to_dict()),
                path=str(self.store.dir_for(save_id, manifest.version_id)),
                created_at=created_at,
            )
            self.db.set_upload_status(upload_id, "completed")

            if preserve:
                conflict = self.db.find_open_conflict(save_id, manifest.version_id)
                if conflict is None:
                    conflict_id = self.db.add_conflict(
                        save_id,
                        previous["version_id"] if previous else "",
                        manifest.version_id,
                        device_id,
                        {
                            "note": (
                                "PC save changed after the upload plan"
                                if stale
                                else "preserved upload for manual conflict resolution"
                            ),
                            "planned_pc_version": expected.get("pc_version"),
                            "current_pc_version": current_pc_version,
                        },
                    )
                    pc_version = previous["version_id"] if previous else None
                else:
                    conflict_id = conflict["id"]
                    pc_version = conflict["pc_version"]
                self.db.add_history(
                    "upload-preserved", "conflict", save_id=save_id, device_id=device_id,
                    to_version=manifest.version_id,
                )
                return {
                    "action": "conflict",
                    "save_id": save_id,
                    "version": manifest.version_id,
                    "conflict": {"id": conflict_id, "pc_version": pc_version},
                    "installed": False,
                    "message": "Your save was stored safely. Choose the winning save in the PC dashboard.",
                }

            installed = False
            pending = None
            if self.settings.sync.install_on_upload:
                installed, pending = self._install_version(
                    save_id,
                    manifest.version_id,
                    reason="iphone-upload",
                    expected_pc_version=expected.get("pc_version"),
                    device_id=device_id,
                )
            else:
                pending_id = self.db.add_pending(
                    save_id,
                    manifest.version_id,
                    json.dumps(
                        {
                            "reason": "automatic install on upload is disabled",
                            "expected_pc_version": expected.get("pc_version"),
                            "device_id": device_id,
                        }
                    ),
                )
                pending = {
                    "id": pending_id,
                    "version": manifest.version_id,
                    "reason": "automatic install on upload is disabled",
                }
            self.db.set_sync_state(save_id, device_id, manifest.version_id)
            self.db.add_history(
                "upload-complete", "ok", save_id=save_id, device_id=device_id,
                to_version=manifest.version_id,
                detail={"installed": installed, "pending": pending},
            )
            return {
                "action": "uploaded",
                "save_id": save_id,
                "version": manifest.version_id,
                "installed": installed,
                "pending": pending,
                "message": (
                    "Save installed on the PC."
                    if installed
                    else "Save stored. It will be installed when Ryujinx is closed."
                ),
            }

    # -- installation -----------------------------------------------------
    def _pending_for(self, save_id: str) -> dict[str, Any] | None:
        for row in self.db.list_pending(status="queued"):
            if row["save_id"] == save_id:
                return {
                    "id": row["id"],
                    "version": row["version_id"],
                    "reason": row["detail"],
                    "created_at": row["created_at"],
                }
        return None

    def _install_version(
        self,
        save_id: str,
        version_id: str,
        reason: str,
        expected_pc_version: str | None,
        device_id: str,
    ) -> tuple[bool, dict | None]:
        pc = self.pc_state(save_id)
        if pc.save is not None:
            target = pc.save.path
        else:
            target = pc_save_target(self.settings, save_id)
        manifest = self.store.load_manifest(save_id, version_id)
        ok, why = self.guard.is_safe(target if target.exists() else None)
        if not ok:
            pending_id = self.db.add_pending(
                save_id,
                version_id,
                json.dumps(
                    {
                        "reason": why,
                        "expected_pc_version": expected_pc_version,
                        "device_id": device_id,
                    }
                ),
            )
            log.info("install of %s deferred: %s", version_id[:12], why)
            return False, {"id": pending_id, "reason": why}
        result = self.installer.install(
            self.store.dir_for(save_id, version_id), manifest, target, reason=reason
        )
        self.db.touch_version(version_id)
        self.db.add_history(
            "install", "ok", save_id=save_id, device_id="pc", to_version=version_id,
            detail=result,
        )
        self.backups.prune()
        return True, None

    def apply_pending(self, save_id: str | None = None) -> list[dict[str, Any]]:
        applied: list[dict[str, Any]] = []
        for row in self.db.list_pending(status="queued"):
            if save_id and row["save_id"] != save_id:
                continue
            pc = self.pc_state(row["save_id"], allow_unsafe_read=True)
            target = pc.save.path if pc.save else pc_save_target(self.settings, row["save_id"])
            ok, why = self.guard.is_safe(target if target.exists() else None)
            if not ok:
                continue
            try:
                pending_detail = json.loads(row["detail"])
            except (TypeError, ValueError):
                pending_detail = {}
            if "expected_pc_version" in pending_detail and pc.manifest is not None:
                current_version = pc.manifest.version_id
                expected_version = pending_detail["expected_pc_version"]
                if current_version == row["version_id"]:
                    self.db.set_pending_status(row["id"], "applied", "save is already installed")
                    continue
                if current_version != expected_version:
                    if pc.save is not None:
                        self._record_pc_version(pc.save)
                    conflict_id = self.db.add_conflict(
                        row["save_id"],
                        current_version,
                        row["version_id"],
                        pending_detail.get("device_id", "pc"),
                        {
                            "note": "PC save changed while an install was queued",
                            "planned_pc_version": expected_version,
                            "current_pc_version": current_version,
                        },
                    )
                    self.db.set_pending_status(
                        row["id"],
                        "conflict",
                        f"PC changed while queued; conflict {conflict_id} needs resolution",
                    )
                    self.db.add_history(
                        "pending-install-conflict",
                        "conflict",
                        save_id=row["save_id"],
                        device_id=pending_detail.get("device_id", "pc"),
                        from_version=expected_version,
                        to_version=row["version_id"],
                        detail={"conflict_id": conflict_id, "current_pc_version": current_version},
                    )
                    continue
            try:
                manifest = self.store.load_manifest(row["save_id"], row["version_id"])
                self.installer.install(
                    self.store.dir_for(row["save_id"], row["version_id"]),
                    manifest,
                    target,
                    reason="deferred-install",
                )
            except GameRunningError as exc:
                self.db.set_pending_status(row["id"], "queued", f"still busy: {exc}")
                continue
            except Exception as exc:  # pragma: no cover - defensive
                self.db.set_pending_status(row["id"], "failed", str(exc))
                log.exception("deferred install failed")
                continue
            self.db.set_pending_status(row["id"], "applied")
            self.db.set_sync_state(row["save_id"], "pc", row["version_id"])
            self.db.touch_version(row["version_id"])
            self.db.add_history(
                "pending-install-applied", "ok", save_id=row["save_id"], device_id="pc",
                to_version=row["version_id"],
            )
            applied.append({"id": row["id"], "version": row["version_id"]})
            self.backups.prune()
        return applied

    # -- download ---------------------------------------------------------
    def _download_payload(self, save_id: str, version_id: str | None) -> dict[str, Any] | None:
        if not version_id:
            return None
        if not self.store.exists(save_id, version_id):
            self.refresh_pc_version(save_id)
        if not self.store.exists(save_id, version_id):
            return None
        manifest = self.store.load_manifest(save_id, version_id)
        files = [
            {
                "path": rel,
                "sha256": entry.sha256,
                "size": entry.size,
                "url": f"/api/v1/sync/download/{version_id}/{rel}",
            }
            for rel, entry in sorted(manifest.files.items())
        ]
        return {
            "version": version_id,
            "save_id": save_id,
            "meta": manifest.meta.to_dict(),
            "files": files,
            "total_size": manifest.total_size,
            "file_count": len(files),
        }

    def read_download_file(self, device_id: str, version_id: str, relpath: str) -> tuple[Path, str]:
        rows = self.db.query("SELECT save_id FROM versions WHERE version_id=?", (version_id,))
        if not rows:
            raise PlanError("unknown version")
        save_id = rows[0]["save_id"]
        from .fsutil import safe_join

        try:
            path = safe_join(self.store.dir_for(save_id, version_id), relpath)
        except ValueError as exc:
            raise PlanError(f"unsafe path {relpath!r}") from exc
        if not path.is_file():
            raise PlanError("file not found")
        manifest = self.store.load_manifest(save_id, version_id)
        entry = manifest.files.get(relpath)
        if entry is None:
            raise PlanError("file not part of this version")
        self.db.add_history(
            "download-file", "ok", save_id=save_id, device_id=device_id,
            to_version=version_id, detail={"path": relpath},
        )
        return path, entry.sha256

    def ack(self, device_id: str, save_id: str, version_id: str) -> dict[str, Any]:
        self.db.set_sync_state(save_id, device_id, version_id)
        self.db.add_history(
            "ack", "ok", save_id=save_id, device_id=device_id, to_version=version_id
        )
        return {"ok": True, "save_id": save_id, "version": version_id}

    def mark_downloaded(self, device_id: str, save_id: str, version_id: str) -> None:
        self.db.add_history(
            "download-start", "ok", save_id=save_id, device_id=device_id, to_version=version_id
        )

    # -- background -------------------------------------------------------
    def poll(self) -> dict[str, Any]:
        """Refresh PC versions and apply queued installs. Called periodically."""
        applied = self.apply_pending()
        detected = []
        for save in discover_saves(self.settings):
            latest = self.db.latest_version(save.save_id)
            if latest is None or latest["version_id"] != save.manifest.version_id:
                updated = self.refresh_pc_version(save.save_id)
                if updated:
                    detected.append({"save_id": save.save_id, "version": updated["version_id"]})
        return {"applied": applied, "detected": detected, "ts": self._clock()}

    # -- conflict resolution ---------------------------------------------
    def resolve_conflict(self, conflict_id: int, choice: str) -> dict[str, Any]:
        row = self.db.get_conflict(conflict_id)
        if row is None:
            raise PlanError("conflict not found")
        if row["resolved_at"]:
            raise PlanError("conflict already resolved")
        if choice not in {"pc", "remote"}:
            raise PlanError("choice must be 'pc' or 'remote'")
        version_id = row["pc_version"] if choice == "pc" else row["remote_version"]
        save_id = row["save_id"]
        if not self.store.exists(save_id, version_id):
            raise PlanError("the chosen version is no longer available")
        latest = self.db.latest_version(save_id)
        installed, pending = self._install_version(
            save_id,
            version_id,
            reason=f"conflict-{choice}",
            expected_pc_version=latest["version_id"] if latest else None,
            device_id=row["device_id"],
        )
        if choice == "pc":
            # The PC copy won: the phone must fetch it instead of re-uploading.
            self.db.set_sync_state(save_id, row["device_id"], FORCE_DOWNLOAD)
        else:
            self.db.set_sync_state(save_id, row["device_id"], version_id)
        self.db.resolve_conflict(conflict_id, f"manual:{choice}")
        self.db.add_history(
            "conflict-resolved", "ok", save_id=save_id, device_id=row["device_id"],
            to_version=version_id, detail={"choice": choice, "pending": pending},
        )
        return {"ok": True, "installed": installed, "pending": pending, "version": version_id}
