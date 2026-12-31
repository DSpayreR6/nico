"""
The option list of the config – for the info window in the text mode and
the brick editor (stage 1 of "suggestions for options", Martin 2026-12-18).

Where it comes from (stage 0, hinweisliste.txt "Optionsliste"):

  NixOS  the options of the evaluated config itself – with a flake
         `nixosConfigurations.<host>.options`, without one
         `import <nixpkgs/nixos> { configuration = …; }`. Every module the
         config imports is in it (sops-nix, disko, own modules), which a
         fixed list of the standard options lacks.
  HM     the type of `home-manager.users` of that same evaluation, given a
         placeholder user (HM asks for home.stateVersion while collecting
         its options). So the HM modules of the host are in it too
         (sharedModules, plasma-manager). Not available without the HM
         NixOS module.

Rules this module keeps:

- Only with consent: reading the nixpkgs of the config in the Nix store is
  reading outside the config directory (hostread.OPTIONS).
- No file: `nix eval` answers on stdout, the list lives in memory only, one
  per config/host/kind, built again when the config changed (fingerprint
  over flake.lock and every .nix file).
- Never from the network: `nix eval --offline` still downloads a flake input
  whose fetcher cache is empty (measured 2026-12-18, also 2026-11-08 in
  validator._nixpkgs_source). The evaluation runs with the proxy pointed at
  a closed port, so such a download fails at once; the interface then says
  the list is available after a dry run or rebuild.
- A flake sees only files git knows: the config is staged first, like before
  a dry run (git_manager.stage_all).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import socket
import subprocess
import threading
from pathlib import Path

from . import config_manager, configfiles
from .userinput import option_line

_P_SEP = "\x1f"

ERR_NO_NIX       = "ERR_OPT_NO_NIX"
ERR_TIMEOUT      = "ERR_OPT_TIMEOUT"
ERR_NOT_LOCAL    = "ERR_OPT_NOT_LOCAL"     # a source would have to be downloaded
ERR_NO_HM        = "ERR_OPT_NO_HM"         # the config has no Home Manager module
ERR_NO_HOST      = "ERR_OPT_NO_HOST"
ERR_EVAL         = "ERR_OPT_EVAL"
ERR_STAGE        = "ERR_OPT_STAGE"

KINDS = ("nixos", "hm")
TIMEOUT = 180

# A closed port: whatever Nix tries to fetch fails without leaving the machine.
_NO_NET = "http://127.0.0.1:9"


def _err(code: str, *params) -> str:
    return _P_SEP.join([code, *(str(p) for p in params)])


class OptionListError(RuntimeError):
    """The message is a code with its data (_err); the interface translates it."""


# ── The Nix expressions ──────────────────────────────────────────────────────
# Read from the environment (NICO_CFG, NICO_HOST), so no path is ever spliced
# into Nix code. Values that throw when forced become "<n/a>".

_SYS_FLAKE = '''
  flake = builtins.getFlake (builtins.getEnv "NICO_CFG");
  sys = flake.nixosConfigurations.${builtins.getEnv "NICO_HOST"};'''

_SYS_CLASSIC = '''
  sys = import <nixpkgs/nixos> {
    configuration = /. + builtins.getEnv "NICO_CFG" + "/configuration.nix"; };'''

_DOCS_NIXOS = '''
  docs = lib.optionAttrSetToDocList sys.options;'''

_DOCS_HM = '''
  et = sys.options.home-manager.users.type.nestedTypes.elemType;
  hmOpts = (et.substSubModules (et.getSubModules ++ [ {
    home.stateVersion = sys.config.system.stateVersion;
    home.username = "nicoplaceholder";
    home.homeDirectory = "/home/nicoplaceholder"; } ])).getSubOptions [ ];
  docs = lib.optionAttrSetToDocList (builtins.removeAttrs hmOpts [ "_module" ]);'''

_TAIL = '''
  lib = sys.pkgs.lib;
  safe = v: let r = builtins.tryEval (builtins.deepSeq v v);
            in if r.success then r.value else "<n/a>";
in map (o: { name = o.name; type = safe (o.type or null);
             description = safe (o.description or null);
             default = safe (o.default or null);
             example = safe (o.example or null);
             readOnly = safe (o.readOnly or false); })
     (builtins.filter (o: o.visible != false && !(o.internal or false)) docs)
'''


def expression(is_flake: bool, kind: str) -> str:
    """The Nix expression that lists the options of one kind."""
    return ("let" + (_SYS_FLAKE if is_flake else _SYS_CLASSIC)
            + (_DOCS_HM if kind == "hm" else _DOCS_NIXOS) + _TAIL)


# ── Which host ───────────────────────────────────────────────────────────────

def pick_host(nixos_dir: str, wanted: str = "") -> str:
    """The host whose options are shown: the one chosen in NiCo, else this
    machine, else the saved default, else the first of the flake. "" without
    a flake (the classic config has one configuration.nix)."""
    if not config_manager.flake_mode(nixos_dir):
        return ""
    from .core import get_flake_hosts
    data = config_manager.load_config(nixos_dir) or {}
    hosts = get_flake_hosts(nixos_dir, data)
    if wanted and wanted in hosts:
        return wanted
    machine = socket.gethostname()
    if machine in hosts:
        return machine
    saved = (config_manager.get_app_settings().get("default_host") or "").strip()
    if saved in hosts:
        return saved
    if hosts:
        return hosts[0]
    raise OptionListError(_err(ERR_NO_HOST))


# ── Fingerprint ──────────────────────────────────────────────────────────────

def fingerprint(nixos_dir: str) -> str:
    """Changes when an option could have come or gone: flake.lock and every
    .nix file of the config (name, size, modification time). Cheap enough to
    take on every request."""
    h = hashlib.sha256()
    root = Path(nixos_dir)
    entries = [(rel, p) for rel, p in configfiles.scan(root).files]
    lock = root / "flake.lock"
    if lock.is_file() and not lock.is_symlink():
        entries.append(("flake.lock", lock))
    for rel, p in sorted(entries):
        try:
            st = p.stat()
            h.update(f"{rel}\0{st.st_size}\0{st.st_mtime_ns}\n".encode())
        except OSError:
            h.update(f"{rel}\0-\n".encode())
    return h.hexdigest()


# ── Building ─────────────────────────────────────────────────────────────────

def _text(v) -> str | None:
    """A default or example as Nix text: docs give literalExpression /
    literalMD as {_type, text}, plain values as JSON."""
    if v is None:
        return None
    if isinstance(v, dict) and v.get("_type") in ("literalExpression", "literalMD"):
        return str(v.get("text", ""))
    if isinstance(v, str):
        return v if v == "<n/a>" else json.dumps(v, ensure_ascii=False)
    return json.dumps(v, ensure_ascii=False)


def _description(v) -> str:
    if isinstance(v, dict) and "text" in v:     # older mdDoc form
        return str(v["text"])
    return v if isinstance(v, str) else ""


def _run_nix(nixos_dir: str, host: str, is_flake: bool, kind: str) -> list:
    env = dict(os.environ)
    env.update({"NICO_CFG": str(Path(nixos_dir)), "NICO_HOST": host,
                "http_proxy": _NO_NET, "https_proxy": _NO_NET,
                "HTTP_PROXY": _NO_NET, "HTTPS_PROXY": _NO_NET,
                "all_proxy": _NO_NET, "ALL_PROXY": _NO_NET})
    env.pop("no_proxy", None)
    env.pop("NO_PROXY", None)
    cmd = ["nix", "eval", "--impure", "--offline", "--json",
           "--extra-experimental-features", "nix-command flakes",
           "--expr", expression(is_flake, kind)]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, env=env,
                           timeout=TIMEOUT, cwd=nixos_dir)
    except FileNotFoundError:
        raise OptionListError(_err(ERR_NO_NIX))
    except subprocess.TimeoutExpired:
        raise OptionListError(_err(ERR_TIMEOUT, TIMEOUT))
    if r.returncode != 0:
        err = r.stderr or ""
        if "unable to download" in err or "Could not connect" in err \
                or "cannot fetch" in err.lower():
            raise OptionListError(_err(ERR_NOT_LOCAL))
        if kind == "hm" and re.search(r"attribute 'home-manager' missing|"
                                      r"option `?home-manager\.users'? does not exist", err):
            raise OptionListError(_err(ERR_NO_HM))
        lines = [ln.strip() for ln in err.splitlines() if ln.strip().startswith("error:")]
        raise OptionListError(_err(ERR_EVAL, (lines[-1] if lines else err.strip()[-300:])))
    try:
        return json.loads(r.stdout)
    except ValueError:
        raise OptionListError(_err(ERR_EVAL, "invalid JSON"))


LIMIT = 50                      # suggestions per answer (stage 2)
SEARCH_LIMIT = 100              # matches listed per search (Tools → search the options)
GROUP_SHOW = 15                 # direct entries shown in the window over a group
MID_MIN = 3                     # typed characters before a match inside a name counts


class OptionList:
    """One evaluated list: exact names plus patterns (`users.users.<name>.uid`)."""

    def __init__(self, raw: list):
        self.exact: dict[str, dict] = {}
        self.patterns: dict[int, list[tuple[tuple, dict]]] = {}
        self.by_first: dict[str, list[tuple[tuple, dict]]] = {}
        for o in raw:
            name = o.get("name")
            if not isinstance(name, str) or not name:
                continue
            entry = {"name": name,
                     "type": o.get("type") if isinstance(o.get("type"), str) else "",
                     "default": _text(o.get("default")),
                     "example": _text(o.get("example")),
                     "description": _description(o.get("description")),
                     "readOnly": o.get("readOnly") is True}
            self.exact[name] = entry
            parts = split_path(name)
            if any(_is_wild(p) for p in parts):
                self.patterns.setdefault(len(parts), []).append((parts, entry))
            if parts:
                self.by_first.setdefault(parts[0], []).append((parts, entry))
        self.firsts = sorted(self.by_first)
        self._low: list[tuple[str, str, dict]] | None = None    # search(), on first use

    def __len__(self) -> int:
        return len(self.exact)

    def children(self, prefix: str, partial: str = "", limit: int = LIMIT) -> list[dict]:
        """What can be written after `prefix.` (stage 2, the suggestions):
        the next name of every option below the prefix, starting with
        `partial`. An entry is a group (more names follow), an option (it
        ends here) or both. A pattern part (`<name>`, `*`) matches any
        written name; a pattern as the next name cannot be suggested.
        Only names starting with `partial` (case ignored), alphabetical.
        Names merely containing it count only from MID_MIN typed characters
        and only when nothing starts with it - one typed "x" listed every
        name with an x somewhere (VM test 2026-12-18)."""
        pre = split_path(prefix)
        n = len(pre)
        low = (partial or "").lower()
        found: dict[str, dict] = {}

        def add(nxt: str, opt: dict | None):
            item = found.get(nxt)
            if item is None:
                item = found[nxt] = {"name": nxt, "group": False, "option": None}
            if opt is None:
                item["group"] = True
            elif item["option"] is None or not any(_is_wild(p) for p in split_path(opt["name"])):
                item["option"] = opt

        if n == 0:
            for first in self.firsts:
                if low not in first.lower():
                    continue
                for parts, entry in self.by_first[first]:
                    add(first, entry if len(parts) == 1 else None)
        else:
            for parts, entry in self.by_first.get(pre[0], ()):
                if len(parts) <= n:
                    continue
                if any(not _is_wild(a) and a != b for a, b in zip(parts, pre)):
                    continue
                nxt = parts[n]
                if _is_wild(nxt) or low not in nxt.lower():
                    continue
                add(nxt, entry if len(parts) == n + 1 else None)

        items = sorted(found.values(), key=lambda i: i["name"].lower())
        starts = [i for i in items if i["name"].lower().startswith(low)]
        if starts or len(low) < MID_MIN:
            items = starts

        out = []
        for item in items[:limit]:
            opt = item["option"]
            out.append({"name": item["name"],
                        "group": item["group"],
                        "type": opt["type"] if opt else "",
                        "value": _insert_value(opt) if opt else ""})
        return out

    def group(self, path: str, show: int = GROUP_SHOW) -> dict | None:
        """Over a name that is no option but has options below it
        (`services.pipewire = {`): how many options it holds and its direct
        entries, at most `show` of them (VM test 2026-12-18, Martin). NixOS
        has no description for a group. None when nothing lies below."""
        pre = split_path(path)
        if not pre:
            return None
        n = len(pre)
        count = 0
        for parts, _entry in self.by_first.get(pre[0], ()):
            if len(parts) > n and all(_is_wild(a) or a == b for a, b in zip(parts, pre)):
                count += 1
        if not count:
            return None
        items = self.children(path, "", limit=len(self.exact) or 1)
        return {"name": ".".join(pre), "count": count,
                "children": [{"name": i["name"], "group": i["group"], "type": i["type"]}
                             for i in items[:show]],
                "more": max(0, len(items) - show)}

    def search(self, q: str, limit: int = SEARCH_LIMIT) -> dict:
        """Tools → "Optionen durchsuchen" (Martin, 2026-12-31): every word of
        q, in the name or the description. Order: the option q itself names
        (also as written in a config, `users.users.anna.uid`), all words in
        the name, the rest; within the names a part that is the word comes
        before one it begins, and that before the word inside a part
        (`ssh`: programs.ssh, services.sshguard, services.openssh), then
        short paths, `enable` before its neighbours. {total, rows: entries}, each with
        the `line` to paste (userinput.option_line)."""
        words = q.lower().split()
        if not words:
            return {"total": 0, "rows": []}
        if self._low is None:
            self._low = [(n.lower(), plain_description(e["description"]).lower(), e)
                         for n, e in self.exact.items()]
        named = self.lookup(q) if len(words) == 1 else None
        found = []
        for name, desc, entry in self._low:
            if entry is named:
                found.append(((0,), entry))
            elif all(w in name for w in words):
                dotted = f".{name}."
                far = sum(0 if f".{w}." in dotted else 1 if f".{w}" in dotted else 2 for w in words)
                found.append(((1, far, name.count("."), not name.endswith(".enable"), name), entry))
            elif all(w in name or w in desc for w in words):
                found.append(((2, not any(w in name for w in words), name.count("."), name), entry))
        found.sort(key=lambda f: f[0])
        return {"total": len(found), "rows": [{**e, "line": option_line(e)} for _k, e in found[:limit]]}

    def lookup(self, path: str) -> dict | None:
        """The option for an attribute path as written in the config:
        `users.users.anna.extraGroups` finds `users.users.<name>.extraGroups`.
        A concrete name beats a pattern; among patterns the one with the
        fewest wildcards wins."""
        parts = split_path(path)
        if not parts:
            return None
        hit = self.exact.get(".".join(parts))
        if hit is not None:
            return hit
        best, best_wild = None, None
        for pat, entry in self.patterns.get(len(parts), ()):
            wild = 0
            for a, b in zip(pat, parts):
                if _is_wild(a):
                    wild += 1
                elif a != b:
                    break
            else:
                if best is None or wild < best_wild:
                    best, best_wild = entry, wild
        return best


def plain_description(text: str) -> str:
    """A description without the marks of its Markdown roles
    ({option}`x` → `x`), for one line or a text console."""
    return re.sub(r"\{(?:option|var|env|command|file|manpage)\}(?=`)", "", text or "")


def _insert_value(opt: dict) -> str:
    """The value a suggestion writes after `name = ` (Martin, 2026-12-18,
    after nixd PR #801): `true` for a yes/no option – its default is nearly
    always false, and nobody writes an option down to repeat that; else the
    example, else the default; nothing when neither fits on a short line."""
    if opt.get("type") == "boolean":
        return "true"
    for v in (opt.get("example"), opt.get("default")):
        if isinstance(v, str) and v and "\n" not in v and len(v) <= 60 and v != "null":
            return v
    return ""


_RE_PART = re.compile(r'"((?:[^"\\]|\\.)*)"|([^.\s]+)')


def split_path(path: str) -> tuple:
    """`services."my-svc".enable` → ("services", "my-svc", "enable")."""
    return tuple(m.group(1) if m.group(1) is not None else m.group(2)
                 for m in _RE_PART.finditer((path or "").strip()))


def _is_wild(part: str) -> bool:
    return part == "*" or (part.startswith("<") and part.endswith(">"))


# ── Cache in memory ──────────────────────────────────────────────────────────

_lock = threading.Lock()
_cache: dict[tuple, tuple[str, OptionList]] = {}   # (dir, host, kind) → (fp, list)


_refreshing: set = set()


def cached(nixos_dir: str, host: str, kind: str) -> OptionList | None:
    """The list if it is there and still matches the config, else None."""
    hit = _cache.get((str(nixos_dir), host, kind))
    if hit is None or hit[0] != fingerprint(nixos_dir):
        return None
    return hit[1]


def current(nixos_dir: str, host: str, kind: str) -> OptionList | None:
    """The list in memory, even an outdated one; an outdated one is built
    again in the background. Saving any .nix changes the fingerprint – a
    "please wait" after every save would be the opposite of "once per
    session" (Martin, 2026-12-18). Only without any list does the interface
    wait (prepare)."""
    key = (str(nixos_dir), host, kind)
    hit = _cache.get(key)
    if hit is None:
        return None
    if hit[0] != fingerprint(nixos_dir) and key not in _refreshing:
        _refreshing.add(key)

        def run():
            try:
                build(nixos_dir, host, kind)
            except Exception:
                pass      # keep the old list; the next request tries again
            finally:
                _refreshing.discard(key)
        threading.Thread(target=run, daemon=True).start()
    return hit[1]


def build(nixos_dir: str, host: str, kind: str) -> OptionList:
    """Evaluate the list (1–3 s, ~400 MB in Nix for that time) unless an
    up-to-date one is in memory. One build at a time."""
    if kind not in KINDS:
        raise ValueError(kind)
    with _lock:
        hit = cached(nixos_dir, host, kind)
        if hit is not None:
            return hit
        is_flake = config_manager.flake_mode(nixos_dir)
        if is_flake:
            from . import git_manager
            # A selection marked outside NiCo stays untouched; the list
            # then misses only files git does not know yet (finding 11).
            ok, msg = git_manager.stage_all(nixos_dir, on_marked="skip")
            if not ok and msg != git_manager.ERR_NO_GIT_REPO:
                raise OptionListError(_err(ERR_STAGE, msg))
        fp = fingerprint(nixos_dir)
        result = OptionList(_run_nix(nixos_dir, host, is_flake, kind))
        # Only one config at a time is open; drop lists of others.
        for key in [k for k in _cache if k[0] != str(nixos_dir)]:
            del _cache[key]
        _cache[(str(nixos_dir), host, kind)] = (fp, result)
        return result


def clear() -> None:
    with _lock:
        _cache.clear()
