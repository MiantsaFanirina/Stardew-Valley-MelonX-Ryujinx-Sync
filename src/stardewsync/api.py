"""HTTP API (FastAPI).

All save traffic is authenticated with a per-device bearer token.  The
dashboard/admin endpoints are restricted to loopback unless an admin token is
supplied.
"""

from __future__ import annotations

import base64
import binascii
import io
import json
import logging
import re
import secrets
import shutil
import stat
import time
import uuid
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from fastapi import (
    Depends,
    FastAPI,
    File,
    Form,
    Header,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
)
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse
from pydantic import BaseModel, Field

from . import __version__
from .auth import AuthService
from .backup import BackupManager, GameRunningError
from .config import Settings, load_settings
from .db import Database
from .discovery import discover_saves, pc_save_target, select_active
from .engine import PlanError, SyncEngine
from .fsutil import human_size, safe_join, safe_relpath, sha256_file
from .gameguard import GameGuard
from .ratelimit import RateLimiter
from .savefiles import (
    InvalidSaveError,
    Manifest,
    SaveMeta,
    build_manifest,
    compute_version_id,
    parse_savegameinfo,
    rank_key,
    validate_save_dir,
)
from .store import VersionStore

log = logging.getLogger(__name__)

SAVE_ID_MAX = 120
LOOPBACK_NAMES = {"127.0.0.1", "::1", "localhost", "testclient"}


# ---------------------------------------------------------------------------
# request models
# ---------------------------------------------------------------------------
class FileModel(BaseModel):
    path: str
    sha256: str = Field(min_length=64, max_length=64)
    size: int = Field(ge=0)
    mtime_ns: int = 0


class SaveModel(BaseModel):
    save_id: str = Field(min_length=1, max_length=SAVE_ID_MAX)
    version: str | None = None
    files: list[FileModel] = Field(default_factory=list, max_length=2000)
    meta: dict[str, Any] = Field(default_factory=dict)
    savegameinfo_b64: str | None = None


class PlanRequest(BaseModel):
    save: SaveModel
    device_name: str = ""


class BeginUploadRequest(BaseModel):
    save: SaveModel
    mode: str = "sync"


class AckRequest(BaseModel):
    save_id: str
    version: str


class PairRequest(BaseModel):
    code: str = Field(min_length=6, max_length=6)
    name: str = Field(default="iPhone", max_length=80)
    platform: str = Field(default="ios", max_length=40)


class ResolveConflictRequest(BaseModel):
    choice: str = Field(pattern="^(pc|remote)$")


class RestoreRequest(BaseModel):
    backup_id: str


@dataclass
class AppState:
    settings: Settings
    db: Database
    auth: AuthService
    engine: SyncEngine
    store: VersionStore
    backups: BackupManager
    guard: GameGuard
    limiter: RateLimiter
    clock: Callable[[], float] = time.time
    started_at: float = field(default_factory=time.time)
    last_poll: dict[str, Any] | None = None
    background: Any = None


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def _valid_save_id(value: str) -> bool:
    if not value or len(value) > SAVE_ID_MAX:
        return False
    if any(ch in value for ch in '/\\:*?"<>|'):
        return False
    if value in {".", ".."} or value.startswith("."):
        return False
    return True


def _build_manifest(payload: SaveModel) -> Manifest:
    if not _valid_save_id(payload.save_id):
        raise HTTPException(status_code=400, detail="invalid save_id")
    entries = []
    for item in payload.files:
        sha = item.sha256.lower()
        try:
            bytes.fromhex(sha)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=f"invalid sha256 for {item.path}") from exc
        entries.append(
            {"path": item.path, "sha256": sha, "size": item.size, "mtime_ns": item.mtime_ns}
        )
    if len({e["path"] for e in entries}) != len(entries):
        raise HTTPException(status_code=400, detail="duplicate file paths")

    meta_dict = dict(payload.meta)
    if payload.savegameinfo_b64:
        try:
            raw = base64.b64decode(payload.savegameinfo_b64, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise HTTPException(status_code=400, detail="savegameinfo_b64 is not valid base64") from exc
        if len(raw) > 2 * 1024 * 1024:
            raise HTTPException(status_code=400, detail="SaveGameInfo is too large")
        try:
            parsed = parse_savegameinfo(raw, payload.save_id)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"SaveGameInfo is invalid: {exc}") from exc
        meta_dict = {**parsed.to_dict(), **meta_dict}
    data = {
        "save_id": payload.save_id,
        "files": entries,
        "meta": meta_dict,
        "version": payload.version or "",
    }
    try:
        manifest = Manifest.from_dict(data)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"invalid save manifest: {exc}") from exc
    computed = compute_version_id(manifest.files)
    if payload.version and payload.version != computed:
        raise HTTPException(
            status_code=409,
            detail={
                "error": "version_mismatch",
                "declared": payload.version,
                "computed": computed,
                "message": "the file list does not produce the declared version hash",
            },
        )
    manifest.version_id = computed
    manifest.meta.save_id = payload.save_id
    if not manifest.meta.mtime_ns:
        manifest.meta.mtime_ns = max((f.mtime_ns for f in manifest.files.values()), default=0)
    return manifest


def _client_ip(request: Request, settings: Settings) -> str:
    if settings.server.trust_proxy_headers:
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _is_loopback(host: str) -> bool:
    return host in LOOPBACK_NAMES or host.startswith("127.")


def _human_ts(value: float | None) -> str | None:
    if not value:
        return None
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(value))


# ---------------------------------------------------------------------------
# app factory
# ---------------------------------------------------------------------------
def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()
    settings.paths.ensure()

    db = Database(settings.database_path)
    store = VersionStore(settings)
    guard = GameGuard(settings)
    backups = BackupManager(settings)
    engine = SyncEngine(settings, db, store, backups, guard)
    auth = AuthService(db, settings)
    limiter = RateLimiter()
    state = AppState(settings, db, auth, engine, store, backups, guard, limiter)

    if db.get_setting("admin_token") is None:
        db.set_setting("admin_token", secrets.token_urlsafe(24))

    app = FastAPI(
        title="StardewSync",
        version=__version__,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.sync = state

    # -- middleware ------------------------------------------------------
    @app.middleware("http")
    async def rate_limit(request: Request, call_next):
        path = request.url.path
        if path.startswith("/api/"):
            ip = _client_ip(request, settings)
            token = request.headers.get("authorization", "")[-16:]
            key = f"{ip}|{token}|{path.split('/')[3] if len(path.split('/')) > 3 else ''}"
            limit = (
                settings.auth.pairing_rate_limit_per_minute
                if path.startswith("/api/v1/pair")
                else settings.auth.rate_limit_per_minute
            )
            allowed, remaining, retry_after = limiter.check(key, limit)
            if not allowed:
                return JSONResponse(
                    {"detail": "rate limit exceeded"},
                    status_code=429,
                    headers={"Retry-After": str(retry_after), "X-RateLimit-Remaining": "0"},
                )
            response = await call_next(request)
            response.headers["X-RateLimit-Remaining"] = str(remaining)
            response.headers["X-Content-Type-Options"] = "nosniff"
            response.headers["Referrer-Policy"] = "no-referrer"
            return response
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    # -- dependencies ----------------------------------------------------
    def require_device(
        request: Request, authorization: str | None = Header(default=None)
    ) -> Any:
        token = ""
        if authorization and authorization.lower().startswith("bearer "):
            token = authorization[7:].strip()
        device = auth.authenticate(token)
        if device is None:
            raise HTTPException(status_code=401, detail="invalid or missing device token")
        db.touch_device(device.device_id, _client_ip(request, settings))
        return device

    def require_admin(request: Request, x_admin_token: str | None = Header(default=None)) -> str:
        host = _client_ip(request, settings)
        if settings.server.admin_local_only and _is_loopback(host):
            return "local"
        expected = db.get_setting("admin_token") or ""
        if x_admin_token and secrets.compare_digest(x_admin_token, expected):
            return "token"
        raise HTTPException(status_code=403, detail="admin access is restricted to the PC")

    # -- public ----------------------------------------------------------
    @app.get("/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "version": __version__,
            "time": state.clock(),
            "uptime_seconds": int(state.clock() - state.started_at),
        }

    @app.get("/", response_class=HTMLResponse)
    def dashboard(request: Request):
        host = _client_ip(request, settings)
        if settings.server.admin_local_only and not _is_loopback(host):
            return HTMLResponse(
                "<h1>StardewSync</h1><p>This dashboard is only available on the PC itself.</p>",
                status_code=403,
            )
        return HTMLResponse(render_dashboard(settings, state))

    @app.post("/api/v1/pair/claim")
    def pair_claim(payload: PairRequest) -> dict[str, Any]:
        issued = auth.claim_pairing_code(payload.code, payload.name, payload.platform)
        if issued is None:
            raise HTTPException(status_code=403, detail="invalid or expired pairing code")
        device = issued.device
        return {
            "device_id": device.device_id,
            "token": issued.token,
            "name": device.name,
            "server": {
                "version": __version__,
                "public_url": settings.public_url or None,
            },
            "instructions": "Store this token in the Shortcut. It is shown only once.",
        }

    # -- device API ------------------------------------------------------
    @app.get("/api/v1/status")
    def device_status(device=Depends(require_device)) -> dict[str, Any]:
        pc = engine.pc_state()
        latest = db.latest_version(pc.manifest.save_id) if pc.manifest else None
        return {
            "device_id": device.device_id,
            "name": device.name,
            "server_time": state.clock(),
            "pc_save": pc.manifest.to_dict() if pc.manifest else None,
            "pc_safe": pc.safe,
            "pc_reason": pc.reason,
            "pc_path": pc.path,
            "latest_version": latest["version_id"] if latest else None,
            "pending": engine._pending_for(pc.manifest.save_id) if pc.manifest else None,
            "saves": [s.to_dict() for s in discover_saves(settings)],
        }

    @app.post("/api/v1/sync/plan")
    def sync_plan(payload: PlanRequest, device=Depends(require_device)) -> dict[str, Any]:
        manifest = _build_manifest(payload.save)
        result = engine.plan(device.device_id, manifest, payload.device_name)
        result["server_time"] = state.clock()
        result["public_url"] = settings.public_url or None
        return result

    @app.post("/api/v1/sync/upload/begin")
    def upload_begin(payload: BeginUploadRequest, device=Depends(require_device)) -> dict[str, Any]:
        manifest = _build_manifest(payload.save)
        if payload.mode not in {"sync", "preserve"}:
            raise HTTPException(status_code=400, detail="mode must be sync or preserve")
        try:
            return engine.begin_upload(device.device_id, manifest, mode=payload.mode)
        except PlanError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.put("/api/v1/sync/upload/{upload_id}/file")
    async def upload_file(
        request: Request,
        upload_id: str,
        path: str = Query(..., min_length=1),
        x_content_sha256: str | None = Header(default=None),
        device=Depends(require_device),
    ) -> dict[str, Any]:
        limit = settings.server.max_upload_mb * 1024 * 1024
        declared = request.headers.get("content-length")
        if declared and int(declared) > limit:
            raise HTTPException(status_code=413, detail="file too large")
        data = await request.body()
        if len(data) > limit:
            raise HTTPException(status_code=413, detail="file too large")
        try:
            return engine.store_upload_file(
                device.device_id, upload_id, path, data, x_content_sha256
            )
        except PlanError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/v1/sync/upload/{upload_id}/complete")
    def upload_complete(upload_id: str, device=Depends(require_device)) -> dict[str, Any]:
        try:
            return engine.complete_upload(device.device_id, upload_id)
        except InvalidSaveError as exc:
            raise HTTPException(status_code=422, detail={"error": "invalid_save", "message": str(exc)}) from exc
        except PlanError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except GameRunningError as exc:
            raise HTTPException(status_code=423, detail=str(exc)) from exc

    @app.get("/api/v1/sync/download/{version_id}/{relpath:path}")
    def download_file(
        version_id: str, relpath: str, device=Depends(require_device)
    ):
        try:
            path, sha = engine.read_download_file(device.device_id, version_id, relpath)
        except PlanError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return FileResponse(
            path,
            media_type="application/octet-stream",
            headers={
                "X-Content-Sha256": sha,
                "Content-Disposition": f'attachment; filename="{Path(relpath).name}"',
                "Cache-Control": "no-store",
            },
        )

    @app.post("/api/v1/sync/ack")
    def sync_ack(payload: AckRequest, device=Depends(require_device)) -> dict[str, Any]:
        return engine.ack(device.device_id, payload.save_id, payload.version)

    # -- bundle API (built-in iOS Shortcuts, no hashing on the phone) -----
    def _resolve_save_id(save_id: str | None) -> str:
        if save_id:
            if not _valid_save_id(save_id):
                raise HTTPException(status_code=400, detail="invalid save_id")
            return save_id
        candidates = discover_saves(settings)
        active = select_active(settings, candidates)
        if active is None:
            raise HTTPException(status_code=404, detail="no save was found on the PC yet")
        return active.save_id

    def _infer_save_id(root: Path) -> str | None:
        for path in sorted(root.iterdir()):
            if path.is_file() and re.fullmatch(r".+_\d+", path.name):
                return path.name
        return None

    def _sync_staged_bundle(staging: Path, save_id: str, device_id: str) -> dict[str, Any]:
        validation = validate_save_dir(staging, save_id, settings.server.max_upload_mb)
        if not validation.ok:
            raise HTTPException(
                status_code=422,
                detail={"error": "invalid_save", "messages": validation.errors},
            )
        manifest = build_manifest(staging, save_id)
        decision = engine.plan(device_id, manifest)
        action = decision.get("action")
        download_url = f"{settings.public_url}/api/v1/bundle/latest?save_id={save_id}"
        if action not in {"upload", "conflict"}:
            return {
                "action": action,
                "reason": decision.get("reason"),
                "save_id": save_id,
                "version": manifest.version_id,
                "download_url": download_url,
                "download_version": (
                    decision.get("download", {}).get("version")
                    if decision.get("download")
                    else None
                ),
            }

        mode = "preserve" if action == "conflict" else "sync"
        session = engine.begin_upload(device_id, manifest, mode=mode)
        for rel in sorted(manifest.files):
            entry = manifest.files[rel]
            result = engine.store_upload_file(
                device_id,
                session["upload_id"],
                rel,
                (staging / rel).read_bytes(),
                entry.sha256,
            )
            if result["sha256"] != entry.sha256:
                raise HTTPException(status_code=400, detail=f"checksum mismatch for {rel}")
        result = engine.complete_upload(device_id, session["upload_id"])
        result["save_id"] = save_id
        result["download_url"] = download_url
        return result

    @app.get("/api/v1/saves")
    def list_saves(device=Depends(require_device)) -> dict[str, Any]:
        discovered = discover_saves(settings)
        active = select_active(settings, discovered)
        items = []
        for save in discovered:
            latest = db.latest_version(save.save_id)
            items.append(
                {
                    "save_id": save.save_id,
                    "version": latest["version_id"] if latest else None,
                    "meta": save.meta.to_dict(),
                    "label": save.meta.label,
                    "updated_at": latest["created_at"] if latest else None,
                }
            )
        return {
            "active": active.save_id if active else None,
            "saves": items,
        }

    @app.get("/api/v1/bundle/latest")
    def bundle_latest(save_id: str | None = None, device=Depends(require_device)):
        """Download the newest stored version as a zip of plain save files.

        This exists for iOS Shortcuts: Shortcuts cannot compute SHA-256, so the
        zip is assembled server-side and can be saved straight into MeloNX's
        save folder.
        """
        sid = _resolve_save_id(save_id)
        with engine._lock(sid):
            engine.refresh_pc_version(sid)
        latest = db.latest_version(sid)
        if latest is None:
            raise HTTPException(status_code=404, detail="no stored version for this save")
        version_id = latest["version_id"]
        ok, problems = store.verify(sid, version_id)
        if not ok:
            raise HTTPException(
                status_code=500,
                detail={"error": "stored version is corrupt", "problems": problems},
            )
        manifest = store.load_manifest(sid, version_id)
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            for rel in sorted(manifest.files):
                archive.write(store.dir_for(sid, version_id) / rel, arcname=rel)
        data = buffer.getvalue()
        return Response(
            content=data,
            media_type="application/zip",
            headers={
                "X-StardewSync-Save-Id": sid,
                "X-StardewSync-Version": version_id,
                "X-StardewSync-Files": str(len(manifest.files)),
                "Content-Disposition": f'attachment; filename="{sid}.zip"',
                "Cache-Control": "no-store",
            },
        )

    @app.post("/api/v1/bundle/upload")
    async def bundle_upload(
        files: list[UploadFile] = File(...),
        save_id: str | None = Form(default=None),
        device=Depends(require_device),
    ) -> dict[str, Any]:
        """Upload a whole save folder without the client hashing anything.

        The server validates the save, hashes it, decides via the normal sync
        engine whether it should win, and stores it with the usual backup and
        conflict guarantees.
        """
        if not files:
            raise HTTPException(status_code=400, detail="no files were uploaded")
        if len(files) > settings.server.max_save_files:
            raise HTTPException(status_code=400, detail="too many files")
        resolved = save_id
        if not resolved:
            for item in files:
                name = Path(item.filename or "").name
                if name != "SaveGameInfo" and re.match(r"^.+_\d+$", name):
                    resolved = name
                    break
        resolved = _resolve_save_id(resolved)

        staging = settings.paths.data / "staging" / f"bundle_{uuid.uuid4().hex}"
        staging.mkdir(parents=True, exist_ok=True)
        try:
            for item in files:
                from .fsutil import safe_relpath

                try:
                    rel = safe_relpath(item.filename or "")
                except ValueError as exc:
                    raise HTTPException(status_code=400, detail=f"unsafe filename: {exc}") from exc
                data = await item.read()
                if len(data) > settings.server.max_upload_mb * 1024 * 1024:
                    raise HTTPException(status_code=413, detail=f"{rel} is too large")
                target = staging / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)

            return _sync_staged_bundle(staging, resolved, device.device_id)
        finally:
            shutil.rmtree(staging, ignore_errors=True)

    @app.post("/api/v1/bundle/sync")
    async def bundle_sync(
        request: Request,
        x_save_id: str | None = Header(default=None),
        device=Depends(require_device),
    ) -> dict[str, Any]:
        """Sync one ZIP archive from Shortcuts without client-side hashing."""
        limit = settings.server.max_upload_mb * 1024 * 1024
        declared = request.headers.get("content-length")
        if declared:
            try:
                if int(declared) > limit:
                    raise HTTPException(status_code=413, detail="archive is too large")
            except ValueError as exc:
                raise HTTPException(status_code=400, detail="invalid Content-Length") from exc

        staging = settings.paths.data / "staging" / f"shortcut_{uuid.uuid4().hex}"
        staging.mkdir(parents=True, exist_ok=False)
        archive_path = staging / ".upload.zip"
        received = 0
        try:
            with archive_path.open("wb") as target:
                async for chunk in request.stream():
                    received += len(chunk)
                    if received > limit:
                        raise HTTPException(status_code=413, detail="archive is too large")
                    target.write(chunk)

            try:
                archive = zipfile.ZipFile(archive_path)
            except (OSError, zipfile.BadZipFile) as exc:
                raise HTTPException(status_code=400, detail="request body is not a valid ZIP archive") from exc

            max_total = limit
            total_uncompressed = 0
            file_count = 0
            entries: list[tuple[zipfile.ZipInfo, str]] = []
            seen: set[str] = set()
            try:
                with archive:
                    for item in archive.infolist():
                        if item.is_dir():
                            continue
                        try:
                            relative = safe_relpath(item.filename)
                        except ValueError as exc:
                            raise HTTPException(status_code=400, detail=f"unsafe archive path: {item.filename!r}") from exc
                        mode = item.external_attr >> 16
                        if stat.S_ISLNK(mode):
                            raise HTTPException(status_code=400, detail="symbolic links are not allowed")
                        normalized = relative.casefold()
                        if normalized in seen:
                            raise HTTPException(status_code=400, detail=f"duplicate archive path: {relative}")
                        seen.add(normalized)
                        file_count += 1
                        total_uncompressed += item.file_size
                        if file_count > settings.server.max_save_files:
                            raise HTTPException(status_code=413, detail="archive contains too many files")
                        if item.file_size > limit or total_uncompressed > max_total:
                            raise HTTPException(status_code=413, detail="expanded archive is too large")
                        entries.append((item, relative))

                    if not entries:
                        raise HTTPException(status_code=400, detail="archive contains no files")

                    root_names = {relative for _, relative in entries}
                    if "SaveGameInfo" not in root_names:
                        wrappers = {
                            relative.split("/", 1)[0]
                            for _, relative in entries
                            if "/" in relative
                            and f"{relative.split('/', 1)[0]}/SaveGameInfo" in root_names
                        }
                        if len(wrappers) == 1:
                            wrapper = next(iter(wrappers))
                            if all(relative.startswith(f"{wrapper}/") for _, relative in entries):
                                entries = [
                                    (item, relative[len(wrapper) + 1 :])
                                    for item, relative in entries
                                ]

                    for item, relative in entries:
                        destination = safe_join(staging, relative)
                        destination.parent.mkdir(parents=True, exist_ok=True)
                        written = 0
                        with archive.open(item) as source, destination.open("wb") as target:
                            while True:
                                chunk = source.read(1024 * 1024)
                                if not chunk:
                                    break
                                written += len(chunk)
                                if written > limit or written > item.file_size:
                                    raise HTTPException(status_code=413, detail="expanded archive entry is too large")
                                target.write(chunk)
                        if written != item.file_size:
                            raise HTTPException(status_code=400, detail=f"truncated archive entry: {relative}")
            except zipfile.BadZipFile as exc:
                raise HTTPException(status_code=400, detail="invalid ZIP entry") from exc

            archive_path.unlink()
            resolved = x_save_id
            if resolved and not _valid_save_id(resolved):
                raise HTTPException(status_code=400, detail="invalid save_id")
            if not resolved:
                resolved = _infer_save_id(staging)
            if not resolved:
                resolved = _resolve_save_id(None)
            return _sync_staged_bundle(staging, resolved, device.device_id)
        finally:
            shutil.rmtree(staging, ignore_errors=True)

    # -- admin API -------------------------------------------------------
    @app.get("/api/v1/admin/state")
    def admin_state(_: str = Depends(require_admin)) -> dict[str, Any]:
        return dashboard_state(state)

    @app.post("/api/v1/admin/poll")
    def admin_poll(_: str = Depends(require_admin)) -> dict[str, Any]:
        state.last_poll = engine.poll()
        return state.last_poll

    @app.post("/api/v1/admin/pairing-code")
    def admin_pairing_code(_: str = Depends(require_admin)) -> dict[str, Any]:
        code, expires = auth.create_pairing_code()
        return {
            "code": code,
            "expires_at": expires,
            "expires_in": int(expires - time.time()),
            "claim_url": f"{settings.public_url}/api/v1/pair/claim" if settings.public_url else None,
        }

    @app.get("/api/v1/admin/backups")
    def admin_backups(_: str = Depends(require_admin)) -> dict[str, Any]:
        items = [b.to_dict() for b in backups.list()]
        return {"count": len(items), "backups": items}

    @app.post("/api/v1/admin/backups/restore")
    def admin_restore(payload: RestoreRequest, _: str = Depends(require_admin)) -> dict[str, Any]:
        info = backups.get(payload.backup_id)
        if info is None:
            raise HTTPException(status_code=404, detail="backup not found")
        ok, problems = backups.verify(payload.backup_id)
        if not ok:
            raise HTTPException(status_code=422, detail={"error": "backup_corrupt", "problems": problems})
        manifest = backups.load_manifest(payload.backup_id)
        pc = engine.pc_state(manifest.save_id, allow_unsafe_read=True)
        target = pc.save.path if pc.save else pc_save_target(settings, manifest.save_id)
        try:
            result = engine.installer.install(info.path, manifest, target, reason="restore")
        except GameRunningError as exc:
            raise HTTPException(status_code=423, detail=str(exc)) from exc
        db.add_history("restore", "ok", save_id=manifest.save_id, device_id="dashboard",
                       to_version=manifest.version_id, detail=result)
        db.set_sync_state(manifest.save_id, "__restore__", manifest.version_id)
        return {"ok": True, **result}

    @app.get("/api/v1/admin/conflicts")
    def admin_conflicts(_: str = Depends(require_admin)) -> dict[str, Any]:
        return {"conflicts": db.list_conflicts()}

    @app.post("/api/v1/admin/conflicts/{conflict_id}/resolve")
    def admin_resolve(
        conflict_id: int, payload: ResolveConflictRequest, _: str = Depends(require_admin)
    ) -> dict[str, Any]:
        try:
            return engine.resolve_conflict(conflict_id, payload.choice)
        except PlanError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/v1/admin/history")
    def admin_history(limit: int = 100, _: str = Depends(require_admin)) -> dict[str, Any]:
        return {"history": db.history(limit=min(max(limit, 1), 500))}

    @app.get("/api/v1/admin/versions")
    def admin_versions(save_id: str, _: str = Depends(require_admin)) -> dict[str, Any]:
        return {"versions": db.list_versions(save_id)}

    @app.get("/api/v1/admin/devices")
    def admin_devices(_: str = Depends(require_admin)) -> dict[str, Any]:
        return {"devices": db.list_devices()}

    @app.post("/api/v1/admin/devices/{device_id}/revoke")
    def admin_revoke(device_id: str, _: str = Depends(require_admin)) -> dict[str, Any]:
        auth.revoke(device_id)
        return {"ok": True}

    # -- background polling ----------------------------------------------
    @app.on_event("startup")
    def startup() -> None:
        log.info(
            "StardewSync %s listening on %s:%s (public_url=%s)",
            __version__,
            settings.server.host,
            settings.server.port,
            settings.public_url,
        )
        try:
            state.last_poll = engine.poll()
        except Exception:  # pragma: no cover - defensive
            log.exception("initial poll failed")
        state.background = _start_background(state)

    @app.on_event("shutdown")
    def shutdown() -> None:
        if state.background is not None:
            state.background.stop()
        db.close()

    return app


# ---------------------------------------------------------------------------
# background worker
# ---------------------------------------------------------------------------
class BackgroundWorker:
    def __init__(self, interval: float = 20.0) -> None:
        import threading

        self.interval = interval
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="stardewsync-poll", daemon=True)

    def start(self) -> "BackgroundWorker":
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        while not self._stop.wait(self.interval):
            try:
                state = getattr(self, "state", None)
                if state is None:
                    return
                state.last_poll = state.engine.poll()
            except Exception:  # pragma: no cover - defensive
                log.exception("background poll failed")


def _start_background(state: AppState) -> BackgroundWorker:
    worker = BackgroundWorker(interval=20.0)
    worker.state = state  # type: ignore[attr-defined]
    return worker.start()


# ---------------------------------------------------------------------------
# dashboard state + HTML
# ---------------------------------------------------------------------------
def dashboard_state(state: AppState) -> dict[str, Any]:
    settings, db, engine = state.settings, state.db, state.engine
    saves = []
    for save in discover_saves(settings):
        latest = db.latest_version(save.save_id)
        baseline = db.get_sync_state(save.save_id, "__never__")
        saves.append(
            {
                **save.to_dict(),
                "latest_version": latest["version_id"] if latest else None,
                "latest_rank": json.loads(latest["rank_key"]) if latest and latest.get("rank_key") else None,
            }
        )
    pc = engine.pc_state(allow_unsafe_read=True)
    guard_status = state.guard.status(pc.path if pc.path else None)
    devices = []
    for row in db.list_devices():
        devices.append(
            {
                "device_id": row["device_id"],
                "name": row["name"],
                "platform": row["platform"],
                "created_at": _human_ts(row["created_at"]),
                "last_seen_at": _human_ts(row["last_seen_at"]),
                "last_ip": row["last_ip"],
                "revoked": bool(row["revoked"]),
                "online": bool(row["last_seen_at"] and time.time() - row["last_seen_at"] < 300),
            }
        )
    pending = []
    for row in db.list_pending(status="queued"):
        detail = row["detail"]
        try:
            parsed_detail = json.loads(detail)
        except (TypeError, ValueError):
            parsed_detail = {}
        pending.append({**row, "detail": parsed_detail.get("reason", detail)})
    return {
        "server": {
            "version": __version__,
            "uptime_seconds": int(state.clock() - state.started_at),
            "public_url": settings.public_url or None,
            "tls": bool(settings.server.tls_cert),
            "port": settings.server.port,
            "data_dir": str(settings.paths.data),
            "title_id": settings.saves.title_id,
        },
        "guard": guard_status.to_dict(),
        "pc": {
            "save": pc.manifest.to_dict() if pc.manifest else None,
            "path": pc.path,
            "reason": pc.reason,
        },
        "saves": saves,
        "latest_version": pc.manifest.version_id if pc.manifest else None,
        "devices": devices,
        "pending": pending,
        "conflicts": db.list_conflicts(only_open=True),
        "history": db.history(limit=40),
        "backups": [b.to_dict() for b in state.backups.list()[:20]],
        "backup_count": len(state.backups.list()),
        "versions": [
            {k: v for k, v in row.items() if k not in {"manifest_json", "path"}}
            for row in (
                db.list_versions(pc.manifest.save_id) if pc.manifest else []
            )[:20]
        ],
        "storage": {
            "bytes": state.store.stats()["bytes"],
            "human": human_size(state.store.stats()["bytes"]),
        },
        "last_poll": state.last_poll,
    }


def render_dashboard(settings: Settings, state: AppState) -> str:
    template = Path(__file__).parent / "templates" / "dashboard.html"
    html = template.read_text(encoding="utf-8")
    return html.replace("__PUBLIC_URL__", settings.public_url or "").replace(
        "__VERSION__", __version__
    )
