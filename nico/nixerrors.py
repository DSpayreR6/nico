"""
Nix error messages in plain words: what failed, in which file and line.

A failed rebuild or dry run ends on whatever nix printed, and that is written
for people who know nix: store paths instead of the user's own file names,
`attribute 'x' missing`, a three-line `Cannot build … 1 dependency failed`
cascade that names nothing. Martin, 2026-12-03: "something like 'error in
file x, line y → …', something a human can read".

This module only *recognises*. It returns codes with data, never sentences:
the interface translates them into seven languages (the same rule as every
other backend message, see testing/routes/test_backend_prose.py). Nothing here
needs the web server, so a dry run from the command line can use it too.

What it does with a message:
  - maps store paths back to the config: `/nix/store/<hash>-source/hosts/a/
    default.nix:12:3` is `hosts/a/default.nix`, line 12 - but only when that
    file is one of the config's own .nix files (configfiles.scan). nixpkgs is
    a `-source` path as well, and `lib/attrsets.nix` is not the user's.
  - matches the message against known shapes (_PATTERNS) and takes the data
    the text needs out of it (option name, package, ...).
  - drops the follow-up errors: `Reason: 1 dependency failed` only says that
    something further down failed, and that one is reported itself.
  - for a package whose builder failed, attaches the last lines it wrote -
    nix itself prints them in the terminal, but not in the JSON log format
    NiCo reads (gittyup, 2026-12-03: the cause was a `CMake Error` there).
  - catches everything else as `unknown`, with the cleaned message, so a
    failure never ends without a line in the box.
"""
from __future__ import annotations

import re
from pathlib import Path

# Terminal colours: nix colours its errors, and so do builders.
_RE_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")

# Quotes as nix writes them: `x', 'x', ‘x’ (packages) and "x".
_Q_OPEN = "[`'‘\"]"
_Q_BODY = "([^'’`\"]+)"
_Q_CLOSE = "['’`\"]"


def _q(body: str = _Q_BODY) -> str:
    return _Q_OPEN + body + _Q_CLOSE


# The name of a derivation: /nix/store/<hash>-gittyup-2.0.0.drv -> gittyup-2.0.0
_RE_DRV = re.compile(r"/nix/store/[a-z0-9]{32}-([^/\s'’`\"]+?)\.drv")
# A store path of a flake source, or of anything else (for display only).
_RE_STORE_SOURCE = re.compile(r"/nix/store/[a-z0-9]{32}-source/")
_RE_STORE_ANY = re.compile(r"/nix/store/[a-z0-9]{32}-")

# How many lines of a failed builder's output are shown.
TAIL_LINES = 15
# Findings per run: the first ones are the cause, the rest repeats it.
MAX_FINDINGS = 5

# Order matters: the first match wins. More specific shapes go first
# (`has been renamed` before the generic `does not exist`).
# Each entry: (code, regex, names of the groups handed to the interface).
_PATTERNS: list[tuple[str, re.Pattern, tuple[str, ...]]] = [
    ("syntax", re.compile(r"syntax error, (.+)"), ("detail",)),
    ("renamed", re.compile(_q() + r" has been renamed to(?:/replaced by)? " + _q()),
     ("old", "new")),
    ("removed", re.compile(
        r"The option " + _q() + r" can no longer be used since it's been removed"
        r"|" + _q() + r" has been removed"), ("name",)),
    ("option_missing", re.compile(r"The option " + _q() + r" does not exist"), ("option",)),
    ("option_type", re.compile(
        r"A definition for option " + _q() + r" is not of type " + _q()), ("option", "type")),
    ("option_conflict", re.compile(
        r"The option " + _q() + r" has conflicting definition values"
        r"|The unique option " + _q() + r" is defined multiple times"), ("option",)),
    ("option_undefined", re.compile(
        r"The option " + _q() + r" (?:is used but not defined|was accessed but has no value defined)"),
     ("option",)),
    ("undefined_variable", re.compile(r"undefined variable " + _q()), ("name",)),
    ("attr_missing", re.compile(r"attribute " + _q() + r" missing"), ("name",)),
    ("pkg_unfree", re.compile(r"Package " + _q() + r".*?has an unfree license", re.S), ("pkg",)),
    ("pkg_insecure", re.compile(r"Package " + _q() + r".*?is marked as insecure", re.S), ("pkg",)),
    ("pkg_broken", re.compile(r"Package " + _q() + r".*?is marked as broken", re.S), ("pkg",)),
    ("pkg_platform", re.compile(
        r"Package " + _q() + r".*?is not (?:available|supported) on the requested hostPlatform", re.S),
     ("pkg",)),
    ("assertion", re.compile(r"Failed assertions:"), ()),
    ("path_missing", re.compile(
        r"path " + _q() + r" does not exist"
        r"|getting status of " + _q() + r": No such file or directory"), ("path",)),
    ("hash_mismatch", re.compile(r"hash mismatch in fixed-output derivation " + _q()), ("drv",)),
    ("download", re.compile(
        r"unable to download " + _q() + r"|Could(?:n't| not) resolve host|Failed to connect to"),
     ("url",)),
    ("disk_full", re.compile(r"No space left on device"), ()),
    ("recursion", re.compile(r"infinite recursion encountered"), ()),
    ("channel_missing", re.compile(
        r"file " + _q() + r" was not found in the Nix search path"), ("name",)),
    ("build_failed", re.compile(
        r"Cannot build " + _q(r"([^'’`\"]+\.drv)") + r".*?Reason: builder failed with exit code (\d+)"
        r"|builder for " + _q(r"([^'’`\"]+\.drv)") + r" failed with exit code (\d+)", re.S),
     ("drv", "exit")),
]

# Follow-up errors: something below failed and is reported on its own.
_RE_CASCADE = re.compile(
    r"Reason: \d+ dependenc(?:y|ies) failed"
    r"|\d+ dependencies couldn't be built"
    r"|Cannot build '[^']+'\.\s*Reason: \d+ dependenc",
    re.S)

# `error:` at the start of a line (possibly indented inside a trace).
_RE_ERROR_LINE = re.compile(r"^\s*error:\s*(.*)$", re.M)


def _clean(text: str) -> str:
    return _RE_ANSI.sub("", text or "").replace("\r", "")


def _short_store(text: str) -> str:
    """`/nix/store/<hash>-gittyup-2.0.0` -> `gittyup-2.0.0` for display."""
    return _RE_STORE_ANY.sub("", text)


def drv_name(drv: str) -> str:
    m = _RE_DRV.search(drv or "")
    return m.group(1) if m else _short_store(drv or "")


class _Config:
    """The config's own .nix files, to tell its paths from nixpkgs'."""

    def __init__(self, nixos_dir: str | Path | None):
        self.root = None
        self.rels: set[str] = set()
        if not nixos_dir:
            return
        self.root = str(Path(nixos_dir)).rstrip("/") + "/"
        try:
            from . import configfiles
            self.rels = set(configfiles.scan(nixos_dir).rels())
        except Exception:
            self.rels = set()

    def rel_of(self, path: str) -> str | None:
        """Config-relative name of a path nix printed, or None."""
        rel = None
        m = _RE_STORE_SOURCE.match(path)
        if m:
            rel = path[m.end():]
        elif self.root and path.startswith(self.root):
            rel = path[len(self.root):]
        if not rel or ".." in rel.split("/"):
            return None
        return rel


# A path followed by an optional :line:col, as nix prints positions:
#   at /nix/store/…-source/configuration.nix:12:3:
#   - In `/home/martin/.nixos-config/hosts/a/default.nix'
_RE_POS = re.compile(r"(/[^\s:'’`\"]+?\.nix)(?::(\d+)(?::(\d+))?)?(?=[\s:'’`\",]|$)")


def _positions(text: str, cfg: _Config) -> list[dict]:
    """Every position in `text` that is one of the config's own files."""
    out = []
    for m in _RE_POS.finditer(text):
        rel = cfg.rel_of(m.group(1))
        if rel is None or rel not in cfg.rels:
            continue
        out.append({"file": rel, "line": int(m.group(2)) if m.group(2) else 0,
                    "col": int(m.group(3)) if m.group(3) else 0, "at": m.start()})
    return out


def _location(block: str, cfg: _Config, code: str) -> dict:
    """Where the error is: file, line, col (line/col 0 = unknown).

    Option errors name the defining files (`- In `file'`): the first one.
    Otherwise the first position in the config after the last `error:` - the
    one nix gives for the error itself; failing that the last one before it,
    which in a trace is the innermost frame in the user's own code.
    """
    pos = _positions(block, cfg)
    if not pos:
        return {}
    if code.startswith("option_"):
        pick = pos[0]
    else:
        last_err = max((m.start() for m in _RE_ERROR_LINE.finditer(block)), default=0)
        after = [p for p in pos if p["at"] >= last_err]
        pick = after[0] if after else pos[-1]
    return {k: pick[k] for k in ("file", "line", "col")}


def _message(block: str) -> str:
    """The line nix put after its last `error:`, or the first line."""
    lines = [m.group(1).strip() for m in _RE_ERROR_LINE.finditer(block)]
    lines = [x for x in lines if x]
    if lines:
        msg = lines[-1]
    else:
        msg = next((x.strip() for x in block.splitlines() if x.strip()), "")
    return _short_store(msg)[:300]


def split_blocks(text: str) -> list[str]:
    """Plain nix output (a dry run) into one block per error.

    A new block starts at `error:` in the first column; an indented `error:`
    belongs to the trace of the block it is in."""
    blocks, cur = [], []
    for line in _clean(text).splitlines():
        if line.startswith("error:") and cur:
            blocks.append("\n".join(cur))
            cur = []
        if cur or line.startswith("error:"):
            cur.append(line)
    if cur:
        blocks.append("\n".join(cur))
    return blocks


def _finding(block: str, cfg: _Config, tails: dict[str, list[str]]) -> dict | None:
    if _RE_CASCADE.search(block):
        return None
    for code, rx, names in _PATTERNS:
        m = rx.search(block)
        if not m:
            continue
        # Alternatives repeat the group names; take the first that matched.
        groups = [g for g in m.groups() if g is not None]
        data = {n: _short_store(groups[i]) if i < len(groups) else ""
                for i, n in enumerate(names)}
        out = {"code": code, "msg": _message(block), "data": data}
        out.update(_location(block, cfg, code))
        if code == "attr_missing":
            dm = re.search(r"Did you mean (?:one of )?(.+?)\?", block)
            if dm:
                data["suggest"] = dm.group(1).strip()
        elif code == "assertion":
            items = re.findall(r"^\s*- (.+)$", block[m.end():], re.M)
            if items:
                out["msg"] = "\n".join(x.strip() for x in items[:5])
        elif code == "path_missing":
            rel = cfg.rel_of(groups[0]) if groups else None
            if rel:
                data["path"] = rel
                # On disk but not seen by the flake: not part of its git tree.
                if rel in cfg.rels:
                    out["code"] = "not_in_git"
        elif code in ("build_failed", "hash_mismatch"):
            drv = groups[0] if groups else ""
            data["drv"] = drv_name(drv)
            if code == "build_failed":
                tail = tails.get(drv) or []
                out["tail"] = [_clean(x).rstrip() for x in tail[-TAIL_LINES:]]
            else:
                sm = re.search(r"specified:\s*(\S+)", block)
                gm = re.search(r"got:\s*(\S+)", block)
                data["specified"] = sm.group(1) if sm else ""
                data["got"] = gm.group(1) if gm else ""
        return out
    return {"code": "unknown", "msg": _message(block), "data": {},
            **_location(block, cfg, "unknown")}


def explain(blocks: list[str], nixos_dir: str | Path | None = None,
            tails: dict[str, list[str]] | None = None) -> list[dict]:
    """Findings for the error messages of one run, cause first.

    `blocks`: one nix error message each (a rebuild's level-0 messages, or a
    dry run's output through split_blocks). `tails`: the last lines each
    builder wrote, by .drv path. Each finding is
    {code, msg, data, file?, line?, col?, tail?}; `unknown` only when no
    message was recognised, so a known cause is not buried under noise.
    """
    cfg = _Config(nixos_dir)
    tails = tails or {}
    known, unknown, seen = [], [], set()
    for raw in blocks:
        block = _clean(raw).strip()
        if not block:
            continue
        f = _finding(block, cfg, tails)
        if f is None:
            continue
        key = (f["code"], f.get("file"), f.get("line"), tuple(sorted(f["data"].items())),
               f["msg"] if f["code"] == "unknown" else "")
        if key in seen:
            continue
        seen.add(key)
        (unknown if f["code"] == "unknown" else known).append(f)
    return (known or unknown[:1])[:MAX_FINDINGS]


def explain_text(text: str, nixos_dir: str | Path | None = None) -> list[dict]:
    """explain() for plain nix output, as a dry run returns it."""
    blocks = split_blocks(text)
    if not blocks and _clean(text).strip():
        blocks = [_clean(text)]
    return explain(blocks, nixos_dir)
