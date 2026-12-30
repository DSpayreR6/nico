"""Where a running NiCo can be found: a small file in the runtime directory.

NiCo Tray (the tray satellite, nico/tray/) has to know whether NiCo runs and
on which port – the browser may be closed, and NiCo picks the next free port
when 8421 is taken. NiCo writes `$XDG_RUNTIME_DIR/nico/instance.json` with
PID, port and version once its port is fixed, and removes it when it ends.
No token goes in: whoever wants to quit NiCo fetches it from the page like
main.py does for a second start.

The runtime directory is per user, in memory, and emptied at logout, so a
file left behind by a crash does not outlive the session; within it, a PID
that no longer runs marks the file as stale (read() returns None).
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from . import atomic


def _runtime_dir() -> Path:
    base = os.environ.get("XDG_RUNTIME_DIR", "")
    if base and Path(base).is_dir():
        return Path(base) / "nico"
    from . import config_manager
    return config_manager._xdg_cache_home() / "nico"


def instance_file() -> Path:
    return _runtime_dir() / "instance.json"


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:      # exists, belongs to someone else: not ours
        return False
    return True


def write(port: int, version: str, ui: str = "web") -> None:
    """Announce this process. Best effort: without the file the tray shows NiCo
    as not running, nothing else depends on it.

    ui: which interface owns this NiCo, "web" or "terminal" (Martin,
    2026-12-25: either browser or NiCo Terminal, never both at once). A
    second `nico` refuses while NiCo Terminal runs; NiCo Terminal offers to
    end a browser NiCo first."""
    f = instance_file()
    try:
        f.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        atomic.write_text(f, json.dumps({"pid": os.getpid(), "port": int(port),
                                         "version": version, "ui": ui}) + "\n")
    except OSError:
        pass


def remove() -> None:
    """Withdraw the announcement - only our own: after a restart the new
    process may already have written its file."""
    f = instance_file()
    try:
        data = json.loads(f.read_text(encoding="utf-8"))  # outside-config
    except (OSError, ValueError):
        return
    if data.get("pid") == os.getpid():
        try:
            f.unlink()
        except OSError:
            pass


def read() -> dict | None:
    """{"pid", "port", "version", "ui"} of the running NiCo, or None (no
    file, a broken one, or a process that is gone). A file from before "ui"
    existed belongs to a browser NiCo."""
    try:
        data = json.loads(instance_file().read_text(encoding="utf-8"))  # outside-config
        pid, port = int(data["pid"]), int(data["port"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if not _alive(pid):
        return None
    ui = data.get("ui") if data.get("ui") in ("web", "terminal") else "web"
    return {"pid": pid, "port": port, "version": str(data.get("version", "")), "ui": ui}


HOST = "127.0.0.1"


def url(port: int) -> str:
    return f"http://{HOST}:{int(port)}/"


def open_running(port: int) -> None:
    """Open the running NiCo in the browser - a new tab, the one way for
    NiCo Tray and a second start of `nico` (Martin 2026-12-27: the tray
    opened it directly, the start menu showed a page first)."""
    open_running_page(port, "")


def open_running_page(port: int, suffix: str) -> None:
    """The same with something after the address ("?do=selfupdate")."""
    from . import browser
    browser.open_url(url(port) + suffix)
