"""Archive of rebuild logs (manifest 0.31.0, part 1; Martin 2026-12-20).

Every rebuild writes its own file into ~/.cache/nico/logs/ - successful ones
too, so the archive shows what happened, not only what failed. The last
KEEP stay, older ones are deleted when a new one is written. Each file is
capped by the writer (routes/rebuild.py, _LOG_MAX_BYTES, incident
2026-09-12), so the archive stays below KEEP × 5 MB.

Name: 2026-12-20_14-03-12_switch_myhost_ok.log - date and time, mode,
host (flake only), result. Everything the list shows is in the name, so
listing reads no file. Only the rebuilds of NiCo for now; NiCo Tray and
nixos-upgrade later (N3).

The single nixos-rebuild.log of earlier versions moves in once, as the
oldest entry (mode "legacy").
"""
from __future__ import annotations

import os
import re
import time
from pathlib import Path

from . import config_manager

KEEP = 10
LOG_DIR = config_manager.REBUILD_LOG_FILE.parent / "logs"
LEGACY = config_manager.REBUILD_LOG_FILE

_NAME_RE = re.compile(
    r"^(\d{4}-\d{2}-\d{2})_(\d{2}-\d{2}-\d{2})_([a-z]+)(?:_([A-Za-z0-9][A-Za-z0-9._-]*?))?_(ok|failed|legacy)\.log$")
_HOST_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


def log_dir() -> Path:
    return LOG_DIR


def new_path(mode: str, hostname: str, success: bool, when: float | None = None) -> Path:
    """Where the log of a run goes. Mode and host are checked: they come
    from the request and end up in a file name."""
    stamp = time.strftime("%Y-%m-%d_%H-%M-%S", time.localtime(when or time.time()))
    mode = mode if re.fullmatch(r"[a-z]+", mode or "") else "rebuild"
    host = f"_{hostname}" if hostname and _HOST_RE.fullmatch(hostname) and "_" not in hostname else ""
    name = f"{stamp}_{mode}{host}_{'ok' if success else 'failed'}.log"
    p = LOG_DIR / name
    n = 2
    while p.exists():                          # two runs in one second
        p = LOG_DIR / name.replace(".log", f"-{n}.log")
        n += 1
    return p


def migrate_legacy() -> None:
    """The one log of earlier versions joins the archive once."""
    try:
        if not LEGACY.is_file() or LEGACY.is_symlink():
            return
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y-%m-%d_%H-%M-%S", time.localtime(LEGACY.stat().st_mtime))
        os.replace(LEGACY, LOG_DIR / f"{stamp}_legacy_legacy.log")
    except OSError:
        pass


def _entries() -> list[dict]:
    out = []
    try:
        files = list(LOG_DIR.iterdir())
    except OSError:
        return out
    for p in files:
        name = p.name
        base = re.sub(r"-\d+\.log$", ".log", name)
        m = _NAME_RE.match(base)
        if not m or p.is_symlink() or not p.is_file():
            continue
        day, clock, mode, host, result = m.groups()
        try:
            size = p.stat().st_size
        except OSError:
            continue
        out.append({"name": name, "date": f"{day} {clock.replace('-', ':')}", "mode": mode,
                    "host": host or "", "result": result, "size": size})
    out.sort(key=lambda e: e["name"], reverse=True)
    return out


def list_logs() -> list[dict]:
    """Newest first."""
    migrate_legacy()
    return _entries()


def prune(keep: int = KEEP) -> None:
    for e in _entries()[keep:]:
        try:
            (LOG_DIR / e["name"]).unlink()
        except OSError:
            pass


def path_of(name: str) -> Path | None:
    """The file for a name from the list - only names the archive itself
    would write, so no path from outside reaches the disk."""
    base = re.sub(r"-\d+\.log$", ".log", name or "")
    if "/" in name or not _NAME_RE.match(base):
        return None
    p = LOG_DIR / name
    return p if p.is_file() and not p.is_symlink() else None


def latest() -> Path | None:
    logs = list_logs()
    return LOG_DIR / logs[0]["name"] if logs else None
