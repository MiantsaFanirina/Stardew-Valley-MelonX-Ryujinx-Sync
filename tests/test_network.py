"""Real network tests.

These start an actual uvicorn server on a loopback TCP port and talk to it with
an ordinary HTTP client, so the socket/HTTPS transport is exercised rather than
only the in-process ASGI test client. They do **not** prove internet
reachability: that requires the user's router port-forward and an external
network, which is documented as an external blocker.
"""

from __future__ import annotations

import json
import socket
import ssl
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import uvicorn

from stardewsync.api import create_app
from stardewsync.tls import generate_self_signed


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def start_server(app, port: int, *, cert: str | None = None, key: str | None = None):
    config = uvicorn.Config(
        app,
        host="127.0.0.1",
        port=port,
        log_level="warning",
        access_log=False,
        ssl_certfile=cert,
        ssl_keyfile=key,
    )
    server = uvicorn.Server(config)
    server.install_signal_handlers = lambda: None  # not the main thread
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    return server, thread


def wait_health(url: str, *, verify: bool = True, timeout: float = 20.0):
    context = None
    if url.startswith("https") and not verify:
        context = ssl.create_default_context()
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
    deadline = time.time() + timeout
    last: Exception | None = None
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url + "/health", timeout=2, context=context) as resp:
                return json.loads(resp.read())
        except (urllib.error.URLError, ConnectionError, OSError) as exc:
            last = exc
            time.sleep(0.25)
    raise AssertionError(f"server did not become healthy: {last}")


def stop_server(server, thread):
    server.should_exit = True
    thread.join(timeout=15)


def test_real_http_and_https_sockets_and_restart(settings, tmp_path: Path):
    port = free_port()
    app = create_app(settings)
    server, thread = start_server(app, port)
    try:
        body = wait_health(f"http://127.0.0.1:{port}")
        assert body["status"] == "ok"
        # A plain TCP request reaches the dashboard too.
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5) as resp:
            assert b"StardewSync" in resp.read()
    finally:
        stop_server(server, thread)
    app.state.sync.db.close()

    # Restart: the same database must still be usable.
    app2 = create_app(settings)
    server2, thread2 = start_server(app2, port)
    try:
        assert wait_health(f"http://127.0.0.1:{port}")["status"] == "ok"
    finally:
        stop_server(server2, thread2)
    app2.state.sync.db.close()

    # HTTPS with a self-signed certificate (used for LAN/testing only).
    cert = tmp_path / "tls" / "cert.pem"
    key = tmp_path / "tls" / "key.pem"
    generate_self_signed(cert, key, hosts=["127.0.0.1", "localhost"])
    tls_port = free_port()
    app3 = create_app(settings)
    server3, thread3 = start_server(
        app3, tls_port, cert=str(cert), key=str(key)
    )
    try:
        assert wait_health(f"https://127.0.0.1:{tls_port}", verify=False)["status"] == "ok"
        # TLS is actually negotiated, not plain HTTP on the same port.
        context = ssl.create_default_context()
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        try:
            urllib.request.urlopen(
                f"http://127.0.0.1:{tls_port}/health", timeout=3
            )
        except (urllib.error.URLError, ConnectionError, OSError):
            pass
        else:  # pragma: no cover - would mean the port is not TLS protected
            raise AssertionError("plain HTTP unexpectedly succeeded on the TLS port")
        assert context is not None
    finally:
        stop_server(server3, thread3)
    app3.state.sync.db.close()
