"""Using NiCo Tray: start it with the session, start and stop it from NiCo (N5).

Decision Martin 2026-12-20: a switch in NiCo's settings, "use NiCo Tray". On =
a file in ~/.config/autostart/ (the freedesktop way, KDE, GNOME and XFCE read
it) and the tray starts now; off = the tray ends and the file goes. Nothing
appears without that click. The switch has no value of its own: the
autostart file is the state.

The autostart file needs a path that stays: a NiCo from `nix profile` or
from the config (environment.systemPackages) has one; a `nix run` lives in a
store path that the next garbage collection may take away, a git checkout
has no `nico-tray` at all - there NiCo offers only "start now" and says why.

The tray announces itself in the runtime directory (tray.json, its PID) so
NiCo can end it; a PID that runs something else is never signalled.
"""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
from pathlib import Path

from .. import atomic, instance

DESKTOP_NAME = "nico-tray.desktop"


def _home() -> Path:
    return Path(os.environ.get("HOME") or Path.home())


def stable_commands() -> list[Path]:
    """Where an installed nico-tray lives under a name that outlasts updates,
    in the order a login shell would find them."""
    user = os.environ.get("USER") or ""
    state = os.environ.get("XDG_STATE_HOME") or str(_home() / ".local" / "state")
    return [_home() / ".nix-profile" / "bin" / "nico-tray",
            Path(state) / "nix" / "profile" / "bin" / "nico-tray",
            Path("/etc/profiles/per-user") / user / "bin" / "nico-tray",
            Path("/run/current-system/sw/bin/nico-tray")]


def stable_command() -> Path | None:
    for p in stable_commands():
        try:
            if p.exists():
                return p
        except OSError:
            continue
    return None


def store_of(path: Path | str | None) -> str | None:
    """/nix/store/<hash>-name a path finally leads into, or None."""
    if not path:
        return None
    try:
        parts = Path(os.path.realpath(path)).parts
    except OSError:
        return None
    if len(parts) > 3 and parts[:3] == ("/", "nix", "store"):
        return str(Path(*parts[:4]))
    return None


def own_store() -> str | None:
    return store_of(__file__)


def autostart_file() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or str(_home() / ".config")
    return Path(base) / "autostart" / DESKTOP_NAME


def autostart_on() -> bool:
    return autostart_file().is_file()


def desktop_entry(command: Path) -> str:
    return ("[Desktop Entry]\n"
            "Type=Application\n"
            "Name=NiCo Tray\n"
            "Comment=NiCo in the system tray\n"
            f"Exec={command}\n"
            "Icon=nico\n"
            "Terminal=false\n"
            "NoDisplay=true\n"
            "X-GNOME-Autostart-enabled=true\n")


def set_autostart(on: bool) -> bool:
    """Write or remove the autostart file. False when it cannot be written
    (no stable command - checked by the caller first)."""
    f = autostart_file()
    if not on:
        try:
            f.unlink()
        except FileNotFoundError:
            pass
        return True
    cmd = stable_command()
    if cmd is None:
        return False
    f.parent.mkdir(parents=True, exist_ok=True)
    atomic.write_text(f, desktop_entry(cmd))
    return True


# ── The running tray ─────────────────────────────────────────────────────────
def pid_file() -> Path:
    return instance._runtime_dir() / "tray.json"


def announce() -> None:
    f = pid_file()
    try:
        f.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        atomic.write_text(f, json.dumps({"pid": os.getpid()}) + "\n")
    except OSError:
        pass


def withdraw() -> None:
    f = pid_file()
    try:
        if json.loads(f.read_text(encoding="utf-8")).get("pid") == os.getpid():  # outside-config
            f.unlink()
    except (OSError, ValueError, AttributeError):
        pass


def _is_tray(pid: int) -> bool:
    """The process `pid` is a NiCo Tray of this user - never signal a PID the
    system has meanwhile given to something else."""
    try:
        cmd = Path(f"/proc/{pid}/cmdline").read_bytes()  # outside-config
    except OSError:
        return False
    return b"nico.tray" in cmd or b"nico-tray" in cmd


def running_pid() -> int | None:
    try:
        pid = int(json.loads(pid_file().read_text(encoding="utf-8"))["pid"])  # outside-config
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return pid if _is_tray(pid) else None


def start() -> None:
    """Start NiCo Tray now: the installed command when there is one, else
    this NiCo's own Python (nix run, git checkout)."""
    cmd = stable_command()
    argv = [str(cmd)] if cmd else [sys.executable, "-m", "nico.tray"]
    subprocess.Popen(argv, start_new_session=True, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def stop() -> bool:
    pid = running_pid()
    if pid is None:
        return False
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError:
        return False
    return True


def newer_installed(start_store: str | None) -> str | None:
    """The installed nico-tray to restart into, or None. Only when this tray
    was started from the installed one (start_store) and that one now leads
    elsewhere - after "Update NiCo", `nix profile upgrade` or a rebuild; a
    tray from `nix run` or a checkout never jumps into the profile."""
    cmd = stable_command()
    if cmd is None or start_store is None or start_store != own_store():
        return None
    now = store_of(cmd)
    return str(cmd) if now and now != start_store else None
