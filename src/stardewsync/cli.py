"""Command line entry point."""

from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import __version__
from .config import Settings, load_settings, project_root
from .logging_setup import configure_logging


def _settings(args: argparse.Namespace) -> Settings:
    settings = load_settings(getattr(args, "config", None))
    return settings


def _print_banner(settings: Settings) -> None:
    print(f"StardewSync {__version__}")
    print(f"  data      : {settings.paths.data}")
    print(f"  backups   : {settings.paths.backups}")
    print(f"  database  : {settings.database_path}")
    print(f"  save root : {settings.saves.ryujinx_save_root}")
    print(f"  public url: {settings.public_url}")


def cmd_serve(args: argparse.Namespace) -> int:
    import uvicorn

    from .api import create_app

    settings = _settings(args)
    configure_logging(settings.paths.logs, settings.log_level)
    _print_banner(settings)
    app = create_app(settings)

    if args.port:
        settings = settings.__class__(
            **{**settings.__dict__, "server": settings.server.__class__(**{**settings.server.__dict__, "port": args.port})}
        )
    ssl_kwargs = {}
    if settings.server.tls_cert and settings.server.tls_key:
        ssl_kwargs = {
            "ssl_certfile": settings.server.tls_cert,
            "ssl_keyfile": settings.server.tls_key,
        }
        print(f"  TLS       : {settings.server.tls_cert}")
    else:
        print("  TLS       : disabled (HTTP). Run `stardewsync tls selfsigned` or `stardewsync acme` for HTTPS.")

    uvicorn.run(
        app,
        host=settings.server.host,
        port=settings.server.port,
        log_level=settings.log_level.lower(),
        proxy_headers=settings.server.trust_proxy_headers,
        forwarded_allow_ips="127.0.0.1",
        **ssl_kwargs,
    )
    return 0


def cmd_supervise(args: argparse.Namespace) -> int:
    """Keep the server alive: restart it if it ever exits."""
    settings = _settings(args)
    configure_logging(settings.paths.logs, settings.log_level)
    from .supervisor import Supervisor, pid_file

    sup = Supervisor(
        [sys.executable, "-m", "stardewsync", "serve", *(["--config", args.config] if args.config else [])],
        cwd=str(project_root()),
        pid_path=pid_file(settings),
    )
    print(f"supervisor started (pid file {pid_file(settings)})")
    return sup.run()


def cmd_pair(args: argparse.Namespace) -> int:
    settings = _settings(args)
    configure_logging(settings.paths.logs, settings.log_level)
    from .auth import AuthService
    from .db import Database

    db = Database(settings.database_path)
    auth = AuthService(db, settings)
    if args.token:
        issued = auth.create_device(args.name, args.platform)
        print(json.dumps({"device_id": issued.device.device_id, "token": issued.token}, indent=2))
        return 0
    code, expires = auth.create_pairing_code()
    print(f"Pairing code: {code}")
    print(f"Valid for   : {int(expires - time.time())} seconds")
    print(f"Claim URL   : {settings.public_url}/api/v1/pair/claim")
    return 0


def cmd_devices(args: argparse.Namespace) -> int:
    settings = _settings(args)
    from .db import Database

    db = Database(settings.database_path)
    if args.revoke:
        db.revoke_device(args.revoke)
        print(f"revoked {args.revoke}")
    for row in db.list_devices():
        print(
            f"{row['device_id']}  {row['name']:<24} {row['platform']:<8} "
            f"revoked={bool(row['revoked'])} last_seen={row['last_seen_at']}"
        )
    return 0


def cmd_scan(args: argparse.Namespace) -> int:
    settings = _settings(args)
    from .discovery import discover_saves

    saves = discover_saves(settings)
    if not saves:
        print("No Stardew Valley save found.")
        print(f"Searched: {settings.saves.ryujinx_save_root} for title {settings.saves.title_id}")
        return 1
    for save in saves:
        print(
            f"{save.save_id:<28} {save.manifest.version_id[:16]}  {save.meta.label}  "
            f"{len(save.manifest.files)} files  {save.path}"
        )
    return 0


def cmd_backup(args: argparse.Namespace) -> int:
    settings = _settings(args)
    configure_logging(settings.paths.logs, settings.log_level)
    from .backup import BackupManager
    from .discovery import discover_saves

    manager = BackupManager(settings)
    if args.action == "list":
        for info in manager.list():
            print(f"{info.backup_id}  {info.reason:<22} {info.total_size:>10}  {info.save_id}")
        return 0
    if args.action == "create":
        save = discover_saves(settings)[0] if discover_saves(settings) else None
        if not save:
            print("no save found")
            return 1
        info = manager.create(save.save_id, save.path, "manual")
        print(json.dumps(info.to_dict(), indent=2))
        return 0
    if args.action == "verify":
        ok, problems = manager.verify(args.backup_id)
        print("ok" if ok else "corrupt:\n" + "\n".join(problems))
        return 0 if ok else 1
    print("use --action list|create|verify")
    return 1


def cmd_tls(args: argparse.Namespace) -> int:
    settings = _settings(args)
    from .tls import describe_certificate, generate_self_signed

    cert = Path(args.cert or settings.paths.config / "tls" / "cert.pem")
    key = Path(args.key or settings.paths.config / "tls" / "key.pem")
    if args.action == "selfsigned":
        generate_self_signed(cert, key, hosts=args.host or None)
        print(f"wrote {cert} and {key}")
        print("Note: iOS does not trust self-signed certificates. Use ACME for the iPhone.")
        print(json.dumps(describe_certificate(cert), indent=2))
        return 0
    print(json.dumps(describe_certificate(cert), indent=2))
    return 0


def cmd_acme(args: argparse.Namespace) -> int:
    settings = _settings(args)
    configure_logging(settings.paths.logs, settings.log_level)
    from .acme import AcmeClient, LE_PRODUCTION, LE_STAGING

    cert = Path(args.cert or settings.paths.config / "tls" / "cert.pem")
    key = Path(args.key or settings.paths.config / "tls" / "key.pem")
    client = AcmeClient(
        directory_url=LE_STAGING if args.staging else LE_PRODUCTION,
        account_key_path=settings.paths.config / "tls" / "account.key",
        email=args.email,
    )
    result = client.issue(
        args.domain,
        cert,
        key,
        challenge_dir=settings.paths.data / "acme",
        challenge_port=args.challenge_port,
    )
    print(json.dumps(result, indent=2))
    print("Restart the service to pick up the new certificate.")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    import urllib.error
    import urllib.request

    settings = _settings(args)
    scheme = "https" if settings.server.tls_cert else "http"
    url = f"{scheme}://127.0.0.1:{settings.server.port}/health"
    try:
        with urllib.request.urlopen(url, timeout=5) as resp:
            print(resp.read().decode())
        return 0
    except (urllib.error.URLError, OSError) as exc:
        print(f"service unreachable at {url}: {exc}")
        return 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="stardewsync", description="StardewSync server")
    parser.add_argument("--config", help="path to config/stardewsync.toml")
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command")

    serve = sub.add_parser("serve", help="run the server")
    serve.add_argument("--port", type=int)
    serve.set_defaults(func=cmd_serve)

    sup = sub.add_parser("supervise", help="run the server under a restarting supervisor")
    sup.set_defaults(func=cmd_supervise)

    pair = sub.add_parser("pair", help="create a device pairing code or token")
    pair.add_argument("--name", default="iPhone")
    pair.add_argument("--platform", default="ios")
    pair.add_argument("--token", action="store_true", help="create a device + token directly")
    pair.set_defaults(func=cmd_pair)

    dev = sub.add_parser("devices", help="list devices, optionally revoke one")
    dev.add_argument("--revoke")
    dev.set_defaults(func=cmd_devices)

    scan = sub.add_parser("scan", help="list discovered PC saves")
    scan.set_defaults(func=cmd_scan)

    backup = sub.add_parser("backup", help="manage backups")
    backup.add_argument("--action", default="list", choices=["list", "create", "verify"])
    backup.add_argument("--backup-id", dest="backup_id")
    backup.set_defaults(func=cmd_backup)

    tls = sub.add_parser("tls", help="certificate utilities")
    tls.add_argument("--action", default="show", choices=["show", "selfsigned"])
    tls.add_argument("--cert")
    tls.add_argument("--key")
    tls.add_argument("--host", action="append")
    tls.set_defaults(func=cmd_tls)

    acme = sub.add_parser("acme", help="obtain a Let's Encrypt certificate (HTTP-01)")
    acme.add_argument("domain")
    acme.add_argument("--email")
    acme.add_argument("--staging", action="store_true")
    acme.add_argument("--cert")
    acme.add_argument("--key")
    acme.add_argument("--challenge-port", type=int, default=80)
    acme.set_defaults(func=cmd_acme)

    status = sub.add_parser("status", help="check the local health endpoint")
    status.set_defaults(func=cmd_status)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "command", None):
        args.command = "serve"
        args.func = cmd_serve
        args.port = None
    return int(args.func(args) or 0)
