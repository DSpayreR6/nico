"""
Look ahead before a rebuild: what will be downloaded, what will be compiled.

`nixos-rebuild dry-build` evaluates the config and lists what the build needs
without building anything. Two things are read from it:

- the download size, for a progress bar with a stable total;
- the derivations that have to be built locally. Most of those are NixOS glue
  (unit files, /etc, the system path) and cost nothing. The expensive ones are
  real packages compiled from source because the binary cache has no copy –
  typically anything with an unfree part, which Hydra never builds.
  bambu-studio is the case that prompted this (Martin, 2026-11-07): compiled
  on every nixpkgs update, and the machine ran out of memory.

Kept free of Flask so it can be used without the web interface.
"""
from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import threading
from pathlib import Path

DRY_BUILD_TIMEOUT = 600   # evaluating a large config can take minutes
_SHOW_CHUNK       = 200   # derivations per `nix derivation show` call

# nix says "this derivation" / "this path" when there is exactly one.
_RE_BUILT   = re.compile(r"^(?:these \d+ derivations|this derivation) will be built:")
_RE_FETCHED = re.compile(
    r"(?:these \d+ paths|this path) will be fetched \(([0-9.]+)\s*([KMGT]i?B) download")
_UNIT_MIB   = {"KiB": 1 / 1024, "MiB": 1, "GiB": 1024, "TiB": 1024 * 1024}


def flake_base(nixos_dir: str, is_git_repo: bool) -> str:
    """The flake the rebuild reads, without the `#…` part.

    In a git repository a git flake (only tracked and staged files), else
    path: - without git, nix would try to copy through the git index and
    fail; the path: prefix makes it read straight from the file system.
    The only place this is decided: the dry run had its own copy with
    path: in git repositories too, and so saw files the rebuild does not
    (revision 2026-11-18, finding 26). Relative `.` - callers run in
    nixos_dir.
    """
    if is_git_repo:
        return "."
    return f"path:{Path(nixos_dir).resolve().as_posix()}"


def flake_ref(nixos_dir: str, hostname: str, is_git_repo: bool) -> str:
    """The flake reference nixos-rebuild gets for this host."""
    return f"{flake_base(nixos_dir, is_git_repo)}#{hostname}"


_RE_INPUT_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_'-]*")


def flake_inputs(nixos_dir: str) -> list[str]:
    """The inputs of the flake that can be updated one by one, sorted.

    Read from flake.lock (`nodes.root.inputs`), not flake.nix: the lock names
    exactly what `nix flake update <input>` accepts, without parsing Nix. A
    root input whose value is a list follows another input and has nothing
    of its own to update. No flake.lock, an unreadable one, or one linked in
    from outside the config (vorgaben.txt): an empty list – the interface
    then only offers "all".
    """
    from nico import configfiles
    root = Path(nixos_dir)
    lock = root / "flake.lock"
    try:
        if configfiles.link_leaves(lock, root):
            return []
        data = json.loads(lock.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    nodes = data.get("nodes") if isinstance(data, dict) else None
    root_node = (nodes or {}).get(data.get("root") or "root") if isinstance(nodes, dict) else None
    inputs = (root_node or {}).get("inputs") if isinstance(root_node, dict) else None
    if not isinstance(inputs, dict):
        return []
    return sorted(name for name, target in inputs.items()
                  if isinstance(target, str) and _RE_INPUT_NAME.fullmatch(name))


def flake_input_ages(nixos_dir: str) -> dict[str, int]:
    """When each updatable input was last changed upstream, as a Unix time:
    `locked.lastModified` of its node in flake.lock (2026-12-06, shown in
    the rebuild dialog next to the input). Same reading rules as
    flake_inputs(); an input without the field is left out."""
    from nico import configfiles
    root = Path(nixos_dir)
    lock = root / "flake.lock"
    try:
        if configfiles.link_leaves(lock, root):
            return {}
        data = json.loads(lock.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    nodes = data.get("nodes") if isinstance(data, dict) else None
    if not isinstance(nodes, dict):
        return {}
    root_node = nodes.get(data.get("root") or "root") or {}
    inputs = root_node.get("inputs") if isinstance(root_node, dict) else None
    ages: dict[str, int] = {}
    for name in flake_inputs(nixos_dir):
        target = (inputs or {}).get(name)
        node = nodes.get(target) if isinstance(target, str) else None
        locked = node.get("locked") if isinstance(node, dict) else None
        ts = locked.get("lastModified") if isinstance(locked, dict) else None
        if isinstance(ts, int) and ts > 0:
            ages[name] = ts
    return ages


def pick_inputs(nixos_dir: str, requested) -> tuple[list[str], str | None]:
    """The inputs a rebuild should update: ([], None) for all of them.

    Only names flake.lock knows are accepted; anything else is refused as a
    whole (ERR_FLAKE_INPUT_UNKNOWN) instead of being dropped, because a
    silently shortened list would update something other than what the
    user ticked. Ticking every input is the same as "all".
    """
    if not requested:
        return [], None
    if not isinstance(requested, list) or not all(isinstance(n, str) for n in requested):
        return [], "ERR_FLAKE_INPUT_UNKNOWN"
    known = flake_inputs(nixos_dir)
    picked = sorted(set(requested))
    if any(n not in known for n in picked):
        return [], "ERR_FLAKE_INPUT_UNKNOWN"
    if picked == known:
        return [], None
    return picked, None


def flake_update_cmd(inputs: list[str] | None = None) -> list[str]:
    """`nix flake update`, limited to the given inputs when there are any."""
    return ["nix", "flake", "update", *(inputs or [])]


def dry_build_cmd(nixos_dir: str, use_flake: bool, flake_arg: str = "",
                  update_flake: bool = False,
                  update_inputs: list[str] | None = None) -> list[str]:
    """`nixos-rebuild dry-build` for the same target the rebuild will build.

    `dry-build`, not `build --dry-run`: the Python rewrite of nixos-rebuild
    rejects the latter. With update_flake the inputs are resolved afresh in
    memory only (`--recreate-lock-file --no-write-lock-file`), so the forecast
    matches a rebuild that runs `nix flake update` first, and flake.lock is
    left untouched. With update_inputs only those are resolved afresh
    (`--update-input`, once per input), like `nix flake update <input> …`.
    """
    if use_flake:
        cmd = ["nixos-rebuild", "dry-build", "--flake", flake_arg]
        if update_flake and update_inputs:
            for name in update_inputs:
                cmd += ["--update-input", name]
            cmd += ["--no-write-lock-file"]
        elif update_flake:
            cmd += ["--recreate-lock-file", "--no-write-lock-file"]
        return cmd
    conf = Path(nixos_dir) / "configuration.nix"
    return ["nixos-rebuild", "dry-build", "-I", f"nixos-config={conf}"]


def parse_dry_build(text: str) -> tuple[list[str], float]:
    """(derivations to build, download size in MiB) from dry-build output."""
    drvs: list[str] = []
    mib = 0.0
    in_built = False
    for line in text.splitlines():
        if _RE_BUILT.match(line):
            in_built = True
            continue
        if in_built:
            s = line.strip()
            if line.startswith((" ", "\t")) and s.startswith("/nix/store/") and s.endswith(".drv"):
                drvs.append(s)
                continue
            in_built = False
        m = _RE_FETCHED.search(line)
        if m:
            mib += float(m.group(1)) * _UNIT_MIB.get(m.group(2), 0)
    return drvs, mib


def _env_of(drv: dict) -> dict:
    """The build environment of one derivation, structured attrs included."""
    env = dict(drv.get("env") or {})
    raw = env.get("__json")
    if isinstance(raw, str):
        try:
            env.update(json.loads(raw))
        except ValueError:
            pass
    if isinstance(drv.get("structuredAttrs"), dict):
        env.update(drv["structuredAttrs"])
    return env


def heavy_from_show(shown: dict) -> list[dict]:
    """Real packages among the output of `nix derivation show`.

    A package built from source has a `src` (or `srcs`) plus `pname` and
    `version` – the mark of mkDerivation. NixOS glue has none of that; a
    helper script may have a `src` but no pname/version. Measured on
    nix-desktop: 0 of 25 glue derivations of an ordinary rebuild match,
    bambu-studio does.
    """
    derivations = shown.get("derivations", shown) if isinstance(shown, dict) else {}
    found: dict[str, dict] = {}
    for drv in derivations.values():
        if not isinstance(drv, dict):
            continue
        env = _env_of(drv)
        if (env.get("src") or env.get("srcs")) and env.get("pname") and env.get("version"):
            name = str(env["pname"])
            found.setdefault(name, {"name": name, "version": str(env["version"])})
    return sorted(found.values(), key=lambda d: d["name"])


def heavy_builds(drvs: list[str], stop=None) -> list[dict]:
    """Ask nix about the derivations and keep the real packages. `stop`:
    a callable, checked before each call to nix - True ends the loop."""
    out: list[dict] = []
    for i in range(0, len(drvs), _SHOW_CHUNK):
        if stop is not None and stop():
            break
        chunk = drvs[i:i + _SHOW_CHUNK]
        try:
            r = subprocess.run(
                ["nix", "--extra-experimental-features", "nix-command",
                 "derivation", "show", *chunk],
                capture_output=True, text=True, timeout=120,
            )
            if r.returncode != 0:
                continue
            out += heavy_from_show(json.loads(r.stdout or "{}"))
        except (OSError, subprocess.TimeoutExpired, ValueError):
            continue
    seen: set[str] = set()
    return [d for d in out if not (d["name"] in seen or seen.add(d["name"]))]


# Cancelling the forecast (Martin, 2026-11-29). "Skip" in the interface used
# to close only the dialog: the dry build ran on for minutes, held the
# reservation, and the rebuild the user wanted was refused as "already
# running". Now skip, closing the page and any other start stop it. One
# forecast at a time - the caller's reservation sees to that.
_proc: subprocess.Popen | None = None
_proc_lock = threading.Lock()
_cancelled = threading.Event()

_UNAVAILABLE = {"ok": False, "heavy": [], "build_count": 0, "fetch_mib": 0.0}


def arm() -> None:
    """Called when a forecast is reserved, before anything of it runs: a
    cancel from then on reaches it, even before its process exists."""
    _cancelled.clear()


def cancel() -> bool:
    """Stop the running forecast. True when there was a process to stop."""
    _cancelled.set()
    with _proc_lock:
        proc = _proc
    if proc is None or proc.poll() is not None:
        return False
    _kill(proc)
    return True


def _kill(proc: subprocess.Popen) -> None:
    # nixos-rebuild starts nix as a child: the whole group goes.
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(proc.pid, sig)
        except (ProcessLookupError, PermissionError, OSError):
            return
        try:
            proc.wait(timeout=3)
            return
        except subprocess.TimeoutExpired:
            continue


def _run_cancellable(cmd: list[str], cwd: str, timeout: float):
    """(returncode, output) of cmd, or None when cancelled, timed out or not
    startable."""
    global _proc
    with _proc_lock:
        if _cancelled.is_set():
            return None
        try:
            proc = subprocess.Popen(cmd, cwd=cwd, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, text=True,
                                    start_new_session=True)
        except OSError:
            return None
        _proc = proc
    try:
        out, _ = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill(proc)
        return None
    finally:
        with _proc_lock:
            _proc = None
    if _cancelled.is_set():
        return None
    return proc.returncode, out or ""


def precheck(nixos_dir: str, use_flake: bool, flake_arg: str = "",
             update_flake: bool = False,
             update_inputs: list[str] | None = None) -> dict:
    """Run the dry build and summarise it.

    Never raises. `ok` is False when the forecast is not available – nix
    missing, evaluation failed, timeout, cancelled (then also
    `cancelled: True`). The caller then simply starts the rebuild, which
    reports a real error far better than a forecast could.
    """
    cmd = dry_build_cmd(nixos_dir, use_flake, flake_arg, update_flake, update_inputs)
    res = _run_cancellable(cmd, nixos_dir, DRY_BUILD_TIMEOUT)
    if res is None:
        return {**_UNAVAILABLE, "cancelled": _cancelled.is_set()}
    code, text = res
    if code != 0:
        return dict(_UNAVAILABLE)
    drvs, mib = parse_dry_build(text)
    heavy = heavy_builds(drvs, stop=_cancelled.is_set) if drvs else []
    if _cancelled.is_set():
        return {**_UNAVAILABLE, "cancelled": True}
    return {"ok": True, "heavy": heavy, "build_count": len(drvs), "fetch_mib": mib}
