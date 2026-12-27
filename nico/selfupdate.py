"""
Updating an installed NiCo from its help menu (Martin, 2026-11-22).

Only a NiCo installed with `nix profile install github:DSpayreR6/nico[/dev]`
can be updated in place: Nix remembers the url it came from, so
`nix profile upgrade <name> --refresh` follows the same branch by itself –
the same command as Update in install.sh. A NiCo started with `nix run` is
fetched fresh on every start, one started from a git checkout (start.sh) is
updated by git; for both the menu entry stays hidden.

The running NiCo is not touched: its files live in the Nix store and stay
there, the new version is used after a restart. Config directory, config.json
and the app settings are not part of the profile. A failed upgrade leaves the
old version installed (Nix switches the profile atomically), and
`nix profile rollback` brings back the previous one.

Network access happens only on the user's click (vorgaben.txt: no silent
remote actions).
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

REPO_MARK = "DSpayreR6/nico"

# Harmless where flakes are already enabled, needed where they are not – the
# same reasoning as install.sh.
_NIX = ["nix", "--extra-experimental-features", "nix-command flakes"]


def running_store_path(here: str | None = None) -> str | None:
    """The store path this NiCo runs from (/nix/store/<hash>-nico-…), or None
    for a git checkout. Its own path, nothing read outside: decides whether
    the menu shows "Update NiCo" at all (revision 2026-11-25, S3/W1)."""
    p = Path(here or __file__).resolve()
    parts = p.parts
    if len(parts) > 3 and parts[:3] == ("/", "nix", "store"):
        return str(Path(*parts[:4]))
    return None


def parse_profile_list(text: str, store_path: str | None = None) -> tuple[str, str] | None:
    """(name, original url) of NiCo in `nix profile list --json` output, or
    None. Matched on the url rather than the name: the name is whatever Nix
    derived, the url is ours (install.sh does the same).

    store_path: only the entry this running NiCo belongs to - the one whose
    storePaths hold it. Without that the first url match won: started from
    a checkout, the update went to the profile and the restart opened the
    checkout again; with two entries (main and dev) the first one was
    updated, not necessarily the running one (revision 2026-11-25, W1).

    Two formats: since Nix 2.20 `elements` is an object keyed by name; before
    it was a list, and upgrade took the index instead of a name."""
    for name, entry in _elements(text):
        if not isinstance(entry, dict):
            continue
        url = str(entry.get("originalUrl") or "")
        # "github:DSpayreR6/nico" or ".../nico/dev", not "nico-something"
        if not (url.startswith("github:") and (url[len("github:"):] == REPO_MARK
                                               or url[len("github:"):].startswith(REPO_MARK + "/"))):
            continue
        if store_path is not None and store_path not in (entry.get("storePaths") or []):
            continue
        return name, url
    return None


def _elements(text: str) -> list[tuple[str, dict]]:
    """(name, entry) of every element in `nix profile list --json` output;
    [] when it cannot be read. Both formats, see parse_profile_list."""
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        return []
    elements = data.get("elements") if isinstance(data, dict) else None
    if isinstance(elements, dict):
        items = list(elements.items())
    elif isinstance(elements, list):
        items = [(str(i), e) for i, e in enumerate(elements)]
    else:
        return []
    return [(n, e) for n, e in items if isinstance(e, dict)]


def _profile_list() -> str | None:
    try:
        res = subprocess.run(_NIX + ["profile", "list", "--json"],
                             capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return res.stdout if res.returncode == 0 else None


def profile_entry(store_path: str | None = None) -> tuple[str, str] | None:
    """The installed NiCo of this user's profile (the one holding
    `store_path`, when given), or None. Reads `nix profile list` - only
    with the release hostread.PROFILE, checked by the caller."""
    text = _profile_list()
    return parse_profile_list(text, store_path) if text is not None else None


def store_path_in(text: str, name: str) -> str | None:
    """The NiCo store path of profile element `name`, or None."""
    for n, entry in _elements(text):
        if n != name:
            continue
        for p in entry.get("storePaths") or []:
            if "-nico-" in str(p):
                return str(p)
    return None


def installed_store_path(name: str) -> str | None:
    """Store path of profile element `name` as it is now - after an upgrade
    the new one. Same release as profile_entry (checked by the caller)."""
    text = _profile_list()
    return store_path_in(text, name) if text is not None else None


def store_version(store: str | None) -> str:
    """"0.29.0-dev (41dc1ed)" of the NiCo in `store`, from the VERSION and
    REVISION files flake.nix stamps in; "" when unreadable. For the line
    old -> new after an update (Martin, 2026-12-19: "so sehe ich nicht was
    sich geändert hat")."""
    if not store:
        return ""
    base = Path(store) / "lib" / "nico" / "nico"

    def _read(fname: str) -> str:
        try:
            return (base / fname).read_text(encoding="utf-8").strip()  # outside-config
        except OSError:
            return ""
    ver, rev = _read("VERSION"), _read("REVISION")
    if rev == "unknown":
        rev = ""
    return f"{ver} ({rev})" if ver and rev else ver


def upgrade_command(name: str) -> list[str]:
    """--refresh: without it Nix may reuse a cached copy of the branch and
    report success without fetching anything new."""
    return _NIX + ["profile", "upgrade", name, "--refresh"]


def versions_after(name: str, store: str | None) -> dict:
    """Old and new version after a successful upgrade, for the web monitor
    and NiCo Tray alike; {} when the profile cannot be read. "same": the
    profile still holds the running store path - nothing new was fetched."""
    new_store = installed_store_path(name)
    if not new_store:
        return {}
    return {"old_version": store_version(store), "new_version": store_version(new_store),
            "same": new_store == store}


def run_upgrade(store: str | None) -> dict:
    """The update without the rebuild monitor (NiCo Tray while NiCo is not
    running, Martin 2026-12-25). Same entry, same command as the help menu.

    {"ok", "output", "error"} plus versions_after(); error is an error code
    when nothing could be started. Reads `nix profile list`: the caller has
    checked the release hostread.PROFILE."""
    entry = profile_entry(store) if store else None
    if entry is None:
        return {"ok": False, "output": "",
                "error": "ERR_NOT_FROM_PROFILE" if profile_entry(None) else "ERR_NOT_INSTALLED"}
    cmd = upgrade_command(entry[0])
    try:
        res = subprocess.run(cmd, cwd=str(Path.home()), stdin=subprocess.DEVNULL,
                             capture_output=True, text=True, timeout=3600)
    except FileNotFoundError:
        return {"ok": False, "output": "", "error": "ERR_NIX_MISSING"}
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout if isinstance(exc.stdout, str) else ""
        return {"ok": False, "output": "$ " + " ".join(cmd) + "\n" + out, "error": ""}
    out = "$ " + " ".join(cmd) + "\n" + (res.stdout or "") + (res.stderr or "")
    result = {"ok": res.returncode == 0, "output": out, "error": ""}
    if result["ok"]:
        result.update(versions_after(entry[0], store))
    return result

