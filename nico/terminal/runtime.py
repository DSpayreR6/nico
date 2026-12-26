"""NiCo Terminal's own NiCo server (stage A, step 1, 2026-12-25).

NiCo Terminal talks to the same backend as the browser, through the same
routes - the locks, the write guard and the git guards live there, and a
direct call into the Python functions would go round them. So it runs the
NiCo server in its own process, without a browser, and ends it on quit.

Browser or NiCo Terminal, never both (Martin, 2026-12-25): a browser NiCo
that runs already is ended first, after asking (take_over); while NiCo
Terminal runs, `nico` refuses to start (main.py) and a browser gets a
notice page (server.py, ui="terminal").
"""
from __future__ import annotations

import socket
import threading
import time
import urllib.error
import urllib.request

from .. import config_manager, instance
from ..version import get_version

HOST = "127.0.0.1"
PREFERRED_PORT = 8421


def running() -> dict | None:
    """The NiCo that runs already, as instance.read() gives it, or None."""
    return instance.read()


def _port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        return s.connect_ex((HOST, port)) != 0


def _free_port() -> int:
    if _port_free(PREFERRED_PORT):
        return PREFERRED_PORT
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind((HOST, 0))
        return s.getsockname()[1]


def _page_token(port: int) -> str | None:
    """The CSRF token of a browser NiCo, read from its page like NiCo Tray
    and a second `nico` do."""
    import re
    try:
        with urllib.request.urlopen(f"http://{HOST}:{port}/", timeout=3) as r:
            page = r.read().decode("utf-8", "replace")
    except (OSError, urllib.error.URLError):
        return None
    m = re.search(r'<meta name="csrf-token" content="([^"]+)"', page)
    return m.group(1) if m else None


def take_over(info: dict, wait: float = 15.0) -> str:
    """End the browser NiCo described by `info` (from running()).

    Returns "" when it is gone, else an error code: ERR_TRAY_UNSAVED (an
    open page has unsaved changes - save there first), a busy code from the
    rebuild guard (a job runs), ERR_NO_TOKEN / ERR_SHUTDOWN (no answer),
    ERR_STILL_RUNNING (asked to quit, did not within `wait` seconds)."""
    port = info["port"]
    token = _page_token(port)
    if not token:
        return "ERR_NO_TOKEN"
    req = urllib.request.Request(f"http://{HOST}:{port}/api/shutdown?from=terminal",
                                 data=b"", method="POST",
                                 headers={"X-CSRF-Token": token})
    try:
        urllib.request.urlopen(req, timeout=5).close()
    except urllib.error.HTTPError as e:
        import json
        try:
            return json.loads(e.read().decode("utf-8")).get("error") or "ERR_SHUTDOWN"
        except ValueError:
            return "ERR_SHUTDOWN"
    except (OSError, urllib.error.URLError):
        return "ERR_SHUTDOWN"
    end = time.monotonic() + wait
    while time.monotonic() < end:
        if running() is None and _port_free(port):
            return ""
        time.sleep(0.2)
    return "ERR_STILL_RUNNING"


class Server:
    """A NiCo server in this process, owned by NiCo Terminal."""

    def __init__(self) -> None:
        from werkzeug.serving import make_server
        from ..server import create_app
        # A fresh start opens this machine's own config, as `nico` does.
        config_manager.open_own_at_start()
        self.app = create_app(ui="terminal")
        self.token = self.app.config["NICO_CSRF"]
        # Bind 8421 straight away and fall back to a free port when it is
        # taken. Asking first (_free_port) and binding after left a gap: two
        # servers starting at the same moment both saw 8421 free, and the
        # second one failed (found 2026-12-26 with the tests running side by
        # side).
        # Werkzeug ends the process on a taken port (sys.exit) instead of
        # raising, so the socket is bound here and handed over.
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)   # as werkzeug
        try:
            sock.bind((HOST, PREFERRED_PORT))
        except OSError:
            sock.bind((HOST, 0))
        sock.listen(128)
        self.port = sock.getsockname()[1]
        self._srv = make_server(HOST, self.port, self.app, threaded=True, fd=sock.fileno())
        sock.close()            # make_server holds its own copy (socket.fromfd)
        self._thread = threading.Thread(target=self._srv.serve_forever, daemon=True)

    def start(self) -> "Server":
        self._thread.start()
        instance.write(self.port, get_version(), ui="terminal")
        return self

    def stop(self) -> None:
        try:
            self._srv.shutdown()
        finally:
            instance.remove()
