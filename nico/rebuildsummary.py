"""
What changed with a rebuild: the summary window after the monitor (Martin,
2026-12-06).

After a successful rebuild NiCo shows what was downloaded, what had to be
built here, and which programs went from which version to which. The
versions come from `nix store diff-closures` between the system that ran
before the build and the one built; "your programs" are the names the
written config asks for - package lists and enabled programs/services
modules (programs.firefox is a module, not a list entry, in Martin's
config) - so a nixpkgs update with hundreds of changed libraries shows the
dozen things the user actually chose, with the rest folded away.

Reading which system runs (/run/current-system, the system profile) needs
the release read_host_generations (vorgaben.txt); the caller checks it.
Kept free of Flask so it can be used without the web interface.
"""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

CURRENT = Path("/run/current-system")
PROFILE = Path("/nix/var/nix/profiles/system")

_ANSI = re.compile(r"\x1b\[[0-9;]*m")
_LINE = re.compile(r"^(?P<name>[^:\s][^:]*):\s+(?P<rest>.+)$")
_SIZE = re.compile(r"^[+-]?\d+(?:\.\d+)?\s*[KMGT]?i?B$")
_DRV = re.compile(r"^[a-z0-9]{32}-(.+)\.drv$")
_WORD = re.compile(r"[A-Za-z_][\w'.-]*")
_NOT_PACKAGES = {"with", "pkgs", "let", "in", "rec", "inherit", "lib", "config",
                 "builtins", "import", "if", "then", "else", "or", "true", "false",
                 "null", "unstable", "self"}


def current_system() -> str:
    """The store path of the system running now, "" if unreadable."""
    try:
        return os.path.realpath(CURRENT) if CURRENT.exists() else ""
    except OSError:
        return ""


def system_after(mode: str) -> str:
    """The system the rebuild produced: running now after switch/test, the
    one for the next start after boot."""
    path = PROFILE if mode == "boot" else CURRENT
    try:
        return os.path.realpath(path) if path.exists() else ""
    except OSError:
        return ""


_GEN_LINK = re.compile(r"^system-(\d+)-link$")


def previous_system(new: str, since: float, profiles: Path = PROFILE.parent) -> str:
    """The system before `new`, worked out afterwards from the generations.

    For a release given only in the summary window (Martin, 2026-12-06):
    switch and boot create a new generation, the one before it is what ran
    before. If the generation of `new` is older than `since` (the start of
    the rebuild), the rebuild created none - nothing changed - and `new`
    itself is returned, so the comparison comes out empty instead of
    showing an older rebuild's changes. "" when `new` is no generation
    (test mode) or the profiles cannot be read.
    """
    if not new:
        return ""
    gens: list[tuple[int, Path]] = []
    try:
        for link in profiles.iterdir():
            m = _GEN_LINK.match(link.name)
            if m:
                gens.append((int(m.group(1)), link))
    except OSError:
        return ""
    gens.sort()
    for i, (_n, link) in enumerate(gens):
        try:
            if os.path.realpath(link) != new:
                continue
            if link.lstat().st_mtime < since:
                return new
            return os.path.realpath(gens[i - 1][1]) if i > 0 else ""
        except OSError:
            return ""
    return ""


def parse_diff_closures(text: str) -> list[dict]:
    """`nix store diff-closures` output → [{name, before, after, size}].

    A line reads `firefox: 142.0 → 143.0, +5.2 MiB`; ∅ stands for "not
    there" (added or removed), several versions are listed with commas.
    Lines with a size only (`glibc: +12 KiB`, same version rebuilt) carry
    no version change and are left out.
    """
    out: list[dict] = []
    for raw in text.splitlines():
        line = _ANSI.sub("", raw).strip()
        m = _LINE.match(line)
        if not m or "→" not in m.group("rest"):
            continue
        parts = [p.strip() for p in m.group("rest").split(",")]
        size = parts.pop() if parts and _SIZE.match(parts[-1]) else ""
        before, _, after = ", ".join(parts).partition("→")
        before, after = before.strip(), after.strip()
        out.append({
            "name": m.group("name").strip(),
            "before": "" if before == "∅" else before,
            "after": "" if after == "∅" else after,
            "size": size,
        })
    return out


def diff_closures(old: str, new: str) -> list[dict] | None:
    """Run diff-closures between two system paths; None if it could not."""
    if not old or not new:
        return None
    if old == new:
        return []
    try:
        r = subprocess.run(
            ["nix", "--extra-experimental-features", "nix-command",
             "store", "diff-closures", old, new],
            capture_output=True, text=True, timeout=120,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if r.returncode != 0:
        return None
    return parse_diff_closures(r.stdout)


def built_name(drv: str) -> str:
    """`/nix/store/<hash>-solidcraft-0.56.0.drv` → `solidcraft-0.56.0`."""
    m = _DRV.match(Path(drv).name)
    return m.group(1) if m else ""


def _true(value_text: str) -> bool:
    from .validator import _active_value
    return _active_value(value_text or "").strip() == "true"


def own_names(nixos_dir: str, host: str | None = None) -> tuple[set[str], bool]:
    """Names of what the config asks for, and whether Flatpak is on.

    From the written files of `host` (validator._scoped_nix_files, active
    assignments only, Nix-Bricks included): the last part of every name in
    environment.systemPackages and home.packages (`kdePackages.kate` →
    `kate`), and every programs.<name> / services.<name> with enable = true.
    A module named unlike its package (services.xserver) simply finds no
    line; nothing is lost, it shows under the other changes.
    """
    from . import nix_parser as _np
    from .validator import _active_value, _scoped_nix_files
    names: set[str] = set()
    flatpak = False
    for _f, _rel, content in _scoped_nix_files(nixos_dir, host):
        for a in _np.assignments(content):
            p = a.path
            if p in (("environment", "systemPackages"), ("home", "packages")):
                body = _active_value(a.value_text or "")
                body = re.sub(r'"(?:[^"\\]|\\.)*"', " ", body)
                for word in _WORD.findall(body):
                    last = word.split(".")[-1]
                    if last and last not in _NOT_PACKAGES and not last[0].isdigit():
                        names.add(last)
            elif len(p) == 3 and p[0] in ("programs", "services") and p[2] == "enable" \
                    and _true(a.value_text):
                names.add(p[1].strip('"'))
                if p[:2] == ("services", "flatpak"):
                    flatpak = True
    return names, flatpak


def _is_own(entry_name: str, own: set[str]) -> bool:
    name = entry_name.lower()
    return any(name == o.lower() for o in own)


def split(entries: list[dict], own: set[str]) -> dict:
    """Your programs, kernel and NixOS, and the rest - in that order."""
    mine, system, rest = [], [], []
    for e in entries:
        if e["name"] == "linux" or e["name"].startswith("nixos-system-"):
            system.append(e)
        elif _is_own(e["name"], own):
            mine.append(e)
        else:
            rest.append(e)
    key = lambda e: e["name"].lower()
    return {"mine": sorted(mine, key=key), "system": sorted(system, key=key),
            "rest": sorted(rest, key=key)}
