"""Real network tests.

These start an actual uvicorn server on a loopback TCP port and talk to it with
an ordinary HTTP client. They do not prove Vercel connectivity or device
synchronization.
"""

from __future__ import annotations

import json
import socket
import threading
import time
import urllib.error
import urllib.request

import uvicorn

from stardewsync.api import create_app


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def start_server(app, port: int):
    config = uvicorn.Config(
        app,
        host="127.0.0.1",
        port=port,
        log_level="warning",
        access_log=False,
    )
    server = uvicorn.Server(config)
    server.install_signal_handlers = lambda: None  # not the main thread
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    return server, thread


def wait_health(url: str, *, timeout: float = 20.0):
    deadline = time.time() + timeout
    last: Exception | None = None
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url + "/health", timeout=2) as resp:
                return json.loads(resp.read())
        except (urllib.error.URLError, ConnectionError, OSError) as exc:
            last = exc
            time.sleep(0.25)
    raise AssertionError(f"server did not become healthy: {last}")


def stop_server(server, thread):
    server.should_exit = True
    thread.join(timeout=15)


def test_real_http_sockets_and_restart(settings):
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
