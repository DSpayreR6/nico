"""Search in all files of the config ("Config durchsuchen", Martin 2026-12-31).

Two answers in one go: files whose name or folder holds the term, and every
line that holds it. Only the config directory, by the same walk as backup and
move (configfiles.scan: no hidden files, no links leading out). The .nix files
always; flake.lock and everything else only when ticked.

`line` counts over the whole file, as an editor outside NiCo shows it. NiCo's
own header lines are not searched: no view lets the user edit them. `n` is the
index of the line's first hit within the file, so that a view showing the same
text can jump to it (search.js openAt, terminal FindBar.open_at).
"""
from __future__ import annotations

from pathlib import Path

from . import configfiles

MAX_BYTES = 2 * 1024 * 1024
MAX_LINES = 500         # listed; the total goes on counting
CLIP = 200              # characters of a line that are sent


def _kind(rel: str) -> str:
    if rel.endswith(".nix"):
        return "nix"
    return "lock" if rel == "flake.lock" or rel.endswith("/flake.lock") else "other"


def _files(nixos_dir: str, lock: bool, other: bool) -> list[tuple[str, Path, str]]:
    found = configfiles.scan(nixos_dir, nix_only=not (lock or other)).files
    want = {"nix"} | ({"lock"} if lock else set()) | ({"other"} if other else set())
    return sorted((rel, p, _kind(rel)) for rel, p in found if _kind(rel) in want)


def _text(path: Path, root: Path) -> str | None:
    """The file as text; None for a binary, too large or unreadable one."""
    try:
        if path.stat().st_size > MAX_BYTES:
            return None
        raw = configfiles.read_bytes(path, root)
    except (OSError, ValueError):
        return None
    return None if b"\0" in raw else raw.decode("utf-8", errors="replace")


def _header_lines(lines: list[str]) -> int:
    """sidebar.js _splitNicoHeader: the lines up to `# nico-version`."""
    return next((i + 1 for i, l in enumerate(lines[:6]) if l.startswith("# nico-version:")), 0)


def _clip(line: str, at: int) -> str:
    """A long line around its first hit (a one-line JSON, a hash list)."""
    if len(line) <= CLIP:
        return line
    start = max(0, min(at - CLIP // 3, len(line) - CLIP))
    return line[start:start + CLIP]


def search(nixos_dir: str, query: str, lock: bool = False, other: bool = False) -> dict:
    needle = query.strip().lower()
    root = Path(nixos_dir).resolve()
    names, files, skipped = [], [], []
    total = listed = 0
    truncated = False
    for rel, path, kind in _files(nixos_dir, lock, other):
        text = _text(path, root)
        view = "editor" if kind != "other" else "viewer"
        if text is None:
            skipped.append(rel)
            view = ""                       # nothing NiCo could show
        if needle in rel.lower():
            names.append({"path": rel, "view": view})
        if text is None:
            continue
        lines = text.split("\n")
        head = _header_lines(lines) if kind == "nix" else 0
        n, rows = 0, []
        for no, line in enumerate(lines[head:], head + 1):
            line = line.rstrip("\r")
            low = line.lower()
            count = low.count(needle)
            if not count:
                continue
            if listed < MAX_LINES:
                rows.append({"line": no, "n": n, "text": _clip(line, low.find(needle)).strip()})
                listed += 1
            else:
                truncated = True
            n += count
        if n:
            total += n
            files.append({"path": rel, "view": view, "count": n, "lines": rows})
    return {"names": names, "files": files, "total": total, "skipped": skipped,
            "truncated": truncated}


def read_other(nixos_dir: str, rel: str) -> str | None:
    """A file the editor does not open, to read only. Only what the search
    itself would list - never a path of its own."""
    root = Path(nixos_dir).resolve()
    for name, path, _kind_ in _files(nixos_dir, True, True):
        if name == rel:
            return _text(path, root)
    return None
