"""Updates from the remote repository through NiCo Tray (manifest 0.31.0, 2b).

Decisions Martin 2026-12-20: NiCo Tray looks at start and on "Check for
updates now"; it fetches as the user (own SSH key), takes the new state only
by fast-forward, lets the Validator check it, and starts nixos-upgrade.service
(polkit, no password - generator.auto_upgrade_lines). Every abort is
reported: whoever does not hear anything believes the machine updates.

Pure steps, no tray: check() and install() take their helpers as arguments,
so the tests drive them with real git repositories and without systemd.
"""
from __future__ import annotations

import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

from .. import autoupgrade, config_manager, git_manager

UNIT = "nixos-upgrade.service"
NET_WAIT = 120.0          # Martin: wait up to 2 minutes for the network
NET_STEP = 15.0

# What check() and install() report. ABORTS are told with "No automatic
# update: <reason>"; "none" only when asked from the menu.
ABORTS = ("missing_link", "missing_remote", "no_upstream", "unreachable", "diverged",
          "local", "unsaved", "busy", "running", "merge", "validator", "start")


@dataclass
class Result:
    kind: str             # off, none, available, started or one of ABORTS
    count: int = 0        # new changes from the remote, findings of the Validator
    detail: str = ""      # git's or systemctl's own words, for the log


def _systemctl(*args: str) -> tuple[int, str]:
    try:
        r = subprocess.run(["systemctl", *args], capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.SubprocessError) as exc:
        return 1, str(exc)
    return r.returncode, (r.stdout + r.stderr).strip()


def unit_known() -> bool:
    """True when this machine has the service: the switch in the panel is on
    for it and was built. Without it NiCo Tray stays silent - nobody asked
    for updates here."""
    rc, out = _systemctl("show", "-p", "LoadState", "--value", UNIT)
    return rc == 0 and out.strip() == "loaded"


def unit_running() -> bool:
    rc, out = _systemctl("is-active", UNIT)
    return out.strip() in ("active", "activating", "reloading", "deactivating")


def start_unit() -> tuple[bool, str]:
    """Start the service without asking for a password: the polkit rule of
    the panel allows exactly this. --no-block: the tray shows the run itself."""
    rc, out = _systemctl("start", "--no-block", "--no-ask-password", UNIT)
    return rc == 0, out


def config_dir() -> str:
    return str(config_manager.get_app_settings().get("nixos_config_dir") or "")


def _git(nixos_dir: str, *args: str, timeout: int = 10) -> tuple[int, str]:
    return git_manager._run(list(args), cwd=nixos_dir, timeout=timeout)


def check(nixos_dir: str, *, fetch=git_manager.git_fetch_remote, sleep=time.sleep,
          wait: float = NET_WAIT) -> Result:
    """Is there something new on the remote that can be installed?"""
    missing = autoupgrade.missing(nixos_dir)
    if "etc_nixos" in missing:
        return Result("missing_link")
    if "remote" in missing:
        return Result("missing_remote")
    rc, _ = _git(nixos_dir, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}")
    if rc != 0:
        return Result("no_upstream")
    # The network often comes seconds after the login (laptop, WLAN).
    deadline = time.monotonic() + wait
    while True:
        ok, out = fetch(nixos_dir)
        if ok:
            break
        if time.monotonic() >= deadline:
            return Result("unreachable", detail=out)
        sleep(NET_STEP)
    rc, out = _git(nixos_dir, "rev-list", "--left-right", "--count", "HEAD...@{u}")
    try:
        ahead, behind = (int(x) for x in out.split())
    except ValueError:
        return Result("unreachable", detail=out)
    if behind == 0:
        return Result("none")           # nothing new (own commits only: not an update)
    if ahead:
        return Result("diverged", behind)
    rc, out = _git(nixos_dir, "status", "--porcelain", "--untracked-files=no")
    if rc != 0 or out.strip():
        return Result("local", behind, out)
    return Result("available", behind)


def validate(nixos_dir: str) -> list[dict]:
    """The Validator as before a rebuild on this machine."""
    from .. import core, validator
    host = validator.running_host() or None
    if not (Path(nixos_dir) / "flake.nix").exists():
        host = None
    return core.run_enabled_validation(nixos_dir, config_manager.load_config(nixos_dir),
                                       host=host, build_here=True)


def install(nixos_dir: str, *, validate=validate, start=start_unit,
            running=unit_running) -> Result:
    """Take the new state and start the service. NiCo's own state (building,
    unsaved) is checked by the caller first: it needs NiCo's answer."""
    if running():
        return Result("running")
    rc, out = _git(nixos_dir, "status", "--porcelain", "--untracked-files=no")
    if rc != 0 or out.strip():
        return Result("local", detail=out)
    rc, out = _git(nixos_dir, "merge", "--ff-only", "@{u}", timeout=60)
    if rc != 0:
        return Result("merge", detail=out)
    # Martin: a warning or an error stops it - the user looks in NiCo. The
    # state that came in stays; nothing is built from it.
    bad = [f for f in validate(nixos_dir) if f.get("severity") in ("error", "warning")]
    if bad:
        return Result("validator", len(bad),
                      "\n".join(f"{f.get('rule_id')}: {f.get('message')}" for f in bad))
    ok, out = start()
    if not ok:
        return Result("start", detail=out)
    return Result("started")


def journal_since(since: float) -> str:
    """What the service wrote since `since`, for the log archive."""
    try:
        r = subprocess.run(["journalctl", "-u", UNIT, "--since", f"@{int(since)}",
                            "-o", "short-iso", "--no-pager"],
                           capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as exc:
        return str(exc)
    return (r.stdout + r.stderr).strip()
