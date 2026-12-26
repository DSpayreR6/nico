"""
Flask application factory and core routes (index, setup, status, themes).
Domain routes live in nico/routes/ and are registered via routes.register_all;
all state lives in config_manager – this package only handles HTTP concerns.
"""

import json
import os
import re
import secrets
import threading
import tomllib
import urllib.error
import urllib.request
from pathlib import Path

from flask import Flask, g, jsonify, render_template, request

from . import configfiles
from . import config_manager, git_manager, outside, routes, settings_spec, validator
from .core import apply_import_result as _apply_import_result_core
from .core import reimport_flake as _reimport_flake_core
from .core import validate_user_path as _validate_user_path
from .version import get_revision, get_version


# Changes with every process: after a restart the browser tab waits for a
# /api/status with a different value before it reloads (2026-11-25).
_INSTANCE = secrets.token_hex(8)

# Open pages and whether they hold unsaved changes (NiCo Tray, Martin
# 2026-12-20): quitting from the tray skips the page's own "save first", so
# it is refused while a page reports something unsaved. Each page reports on
# every change and every 20 s; one silent for PAGE_STALE seconds (browser
# crashed, laptop asleep) no longer counts. In memory only.
PAGE_STALE = 60.0
# Third field: what the page waits for from the user ("sudo", "question",
# "" - NiCo Tray shows it, Martin 2026-12-20: green during the password
# prompt of a rebuild looked like "nothing to do").
_pages: dict[str, tuple[bool, float, str]] = {}
_pages_lock = threading.Lock()


def unsaved_pages() -> int:
    import time
    now = time.monotonic()
    with _pages_lock:
        return sum(1 for dirty, seen, _w in _pages.values() if dirty and now - seen < PAGE_STALE)


def waiting_for_user() -> str:
    """What an open page waits for from the user, "" when nothing."""
    import time
    now = time.monotonic()
    with _pages_lock:
        for _d, seen, waiting in _pages.values():
            if waiting and now - seen < PAGE_STALE:
                return waiting
    return ""


# Quitting tells the open pages first (Martin 2026-12-20): a page that only
# notices missing answers cannot tell a quit from a crash. Set on quit; each
# page's next sign of life gets "quitting" back and shows "NiCo was quit".
# The exit waits until every live page has had it, at most QUIT_WAIT seconds.
QUIT_WAIT = 6.0
_quit_at: float | None = None


def _pages_told(since: float) -> bool:
    import time
    now = time.monotonic()
    with _pages_lock:
        return all(seen >= since for _d, seen, _w in _pages.values() if now - seen < PAGE_STALE)


def _quit_after_pages() -> None:
    import time
    end = time.monotonic() + QUIT_WAIT
    while time.monotonic() < end and not _pages_told(_quit_at):
        time.sleep(0.1)
    _exit_soon()

_THEMES_DIR = Path(__file__).parent / "static" / "themes"
# German texts of NiCo itself (not of the config): first paint of the
# settings rows built from settings_spec.py, read once at start.
_DE_TEXTS = json.loads(
    (Path(__file__).parent / "static" / "lang" / "de.json").read_text(encoding="utf-8")  # outside-config
)
_DEFAULT_THEME = "catppuccin-mocha"
_NIXOS_CHANNELS_URL = "https://nix-channels.s3.amazonaws.com?delimiter=/"
# The only channel list NiCo has without the release to fetch one
# (hostread.NET_CHANNELS, off by default since 2026-12-15) – keep it current
# with every NixOS release: unstable plus the four newest stable ones, like
# _sort_nixos_channels. The interface has no copy of its own.
_FALLBACK_NIXOS_CHANNELS = [
    "nixos-unstable",
    "nixos-26.11",
    "nixos-26.05",
    "nixos-25.11",
    "nixos-25.05",
]
_NIXOS_CHANNEL_RE = re.compile(r"\bnixos-(?:unstable|\d{2}\.\d{2})\b")


def _sort_nixos_channels(channels: set[str], stable_limit: int = 4) -> list[str]:
    stable = sorted(
        (c for c in channels if re.fullmatch(r"nixos-\d{2}\.\d{2}", c)),
        key=lambda c: tuple(int(part) for part in c.removeprefix("nixos-").split(".")),
        reverse=True,
    )
    result = ["nixos-unstable"]
    result.extend(stable[:stable_limit])
    return result


def _fetch_nixos_channels() -> tuple[list[str], str]:
    try:
        req = urllib.request.Request(
            _NIXOS_CHANNELS_URL,
            headers={"User-Agent": "NiCo channel updater"},
        )
        with urllib.request.urlopen(req, timeout=4) as resp:
            html = resp.read(200_000).decode("utf-8", errors="replace")
        channels = set(_NIXOS_CHANNEL_RE.findall(html))
        if "nixos-unstable" not in channels:
            channels.add("nixos-unstable")
        result = _sort_nixos_channels(channels)
        if len(result) > 1:
            return result, "remote"
    except (OSError, urllib.error.URLError, TimeoutError, UnicodeError):
        pass
    return list(_FALLBACK_NIXOS_CHANNELS), "fallback"

def _load_theme_css(theme_name: str) -> str:
    if not isinstance(theme_name, str) or not theme_name \
            or "/" in theme_name or ".." in theme_name:
        theme_name = _DEFAULT_THEME
    toml_path = _THEMES_DIR / theme_name / "theme.toml"
    if not toml_path.exists():
        toml_path = _THEMES_DIR / _DEFAULT_THEME / "theme.toml"
    try:
        with open(toml_path, "rb") as f:  # outside-config
            data = tomllib.load(f)
        css_vars = "\n".join(
            f"  --{k}: {v};" for k, v in data.get("vars", {}).items()
        )
        return f":root {{\n{css_vars}\n}}"
    except Exception:
        return ""


def _root_fstype() -> str:
    """Filesystem type of / on this machine ("" when it cannot be determined,
    or when reading this machine is not released – the form hint then stays
    away, hostread.py)."""
    from . import hostread
    if not hostread.allowed(hostread.VALIDATOR):
        return ""
    mount = validator._findmnt_of("/")
    return mount[1] if mount else ""


def _exit_soon() -> None:
    """End the process shortly after the answer went out (quit, restart).
    os._exit skips atexit, so the announcement for NiCo Tray is withdrawn
    here (nico/instance.py)."""
    threading.Event().wait(0.3)
    from . import instance
    instance.remove()
    os._exit(0)


# The page a browser gets while NiCo Terminal owns this NiCo (Martin,
# 2026-12-25: browser or terminal, never both). German and English for now;
# the other languages come when NiCo Terminal is finished (decision of the
# same day) - until then it lives on the branch nico-terminal only.
_TERMINAL_PAGE = {
    "de": ("NiCo Terminal ist geöffnet",
           "Dieser NiCo wird gerade in NiCo Terminal bedient. Browser und "
           "Terminal gleichzeitig gibt es nicht – beende NiCo Terminal (F10) "
           "und starte NiCo dann neu."),
    "en": ("NiCo Terminal is open",
           "This NiCo is in use in NiCo Terminal. Browser and terminal at the "
           "same time is not possible – quit NiCo Terminal (F10), then start "
           "NiCo again."),
}


def create_app(ui: str = "web") -> Flask:
    """ui: the interface that owns this NiCo, "web" or "terminal". With
    "terminal" the page in a browser is only a notice (_TERMINAL_PAGE)."""
    app = Flask(__name__)
    app.config["NICO_UI"] = ui
    # Preserve dict insertion order in JSON responses (needed for brick_blocks ordering)
    app.json.sort_keys = False

    # One CSRF token per server process – regenerated on each start
    _csrf_token = secrets.token_hex(32)
    # NiCo Terminal runs this app in its own process and takes the token
    # from here; the page it would read it from is only a notice then.
    app.config["NICO_CSRF"] = _csrf_token

    # DNS-rebinding guard: NiCo binds to 127.0.0.1, but a hostile domain can
    # resolve to 127.0.0.1 and read API responses from a browser. Reject any
    # request whose Host header is not a local one.
    _ALLOWED_HOST_NAMES = {"127.0.0.1", "localhost", "[::1]", "::1"}

    @app.before_request
    def _note_tab():
        # Which browser tab this request comes from (core.js sends it with
        # every /api/ request): NiCo's own last write is "not from outside"
        # for the tab that made it only (outside.py, two-tab bug 2026-12-06).
        tab = request.headers.get("X-NiCo-Tab", "")
        outside.set_tab(tab[:64] if tab else None)

    @app.before_request
    def _check_host_header():
        host = request.host or ""
        if host.startswith("["):                      # IPv6: [::1]:5000
            hostname = host.split("]", 1)[0] + "]"
        else:
            hostname = host.rsplit(":", 1)[0]
        if hostname not in _ALLOWED_HOST_NAMES:
            return jsonify({"error": "ERR_HOST_HEADER"}), 403

    @app.after_request
    def _checkpoint_header(resp):
        # A write whose checkpoint failed (core.checkpoint_after_write): the
        # reason travels as a header, so core.js tells the user once for every
        # write path - no caller in the page has to read a body field for it
        # (revision 2026-12-19, finding 02). URL-encoded: git's output holds
        # line breaks, which a header cannot carry.
        from flask import g
        from urllib.parse import quote
        err = getattr(g, "nico_checkpoint_error", None)
        if err:
            resp.headers["X-NiCo-Checkpoint-Error"] = quote(str(err)[:2000], safe="")
        # A file linked in from outside that a route ran into (configfiles.
        # refuse_link_out, finding 06): named once, whichever route it was.
        link = getattr(g, "nico_link_out", None)
        if link:
            resp.headers["X-NiCo-Link-Out"] = quote(str(link)[:1000], safe="")
        # Changes marked outside NiCo held a checkpoint or a staging back
        # (git_manager.index_marked_outside, finding 11): the page asks.
        skipped = getattr(g, "nico_checkpoint_skipped", None)
        if skipped:
            # Whole names only, as many as fit, plus how many more: cutting
            # the JSON text made it invalid with many files, and the page
            # dropped the warning (Codex re-check 2026-12-19).
            import json as _json
            files, more = list(skipped), 0
            while len(files) > 1 and len(_json.dumps(files)) > 1800:
                files.pop()
                more += 1
            if len(_json.dumps(files)) > 1800:
                files = [files[0][:200] + "…"]
            resp.headers["X-NiCo-Checkpoint-Skipped"] = quote(_json.dumps({
                "files": files, "more": more,
                "pushed": bool(getattr(g, "nico_checkpoint_skipped_pushed", False)),
            }), safe="")
        if getattr(g, "nico_index_marked", False):
            resp.headers["X-NiCo-Index-Marked"] = "1"
        return resp

    # One answer for every route that would regenerate a file NiCo cannot
    # represent: save_config/save_host_config raise, nothing was written.
    # A file linked in from outside the config that a route did not catch
    # itself (configfiles.refuse_link_out, revision 2026-12-19, finding 06):
    # refused with its name, not a 500.
    from .configfiles import LinkOutError

    @app.errorhandler(LinkOutError)
    def _link_out(exc):
        return jsonify({"error": str(exc), "file": exc.rel}), 409

    @app.errorhandler(config_manager.NotMappableError)
    def _not_mappable(exc):
        return jsonify({"error": "ERR_NOT_MAPPABLE", "file": exc.rel_path}), 409

    # Sudo-Passwort-Nonces: nonce → (password, expiry_timestamp)
    # POST /api/sudo/acquire speichert, rebuild_stream/symlink lesen einmalig.
    import time as _time_mod
    _sudo_nonces: dict[str, tuple[str, float]] = {}

    # ------------------------------------------------------------------ helpers

    def _nixos_dir() -> str | None:
        return config_manager.get_nixos_config_dir()

    def _require_setup():
        """Return (nixos_dir, None) or (None, error_response)."""
        d = _nixos_dir()
        if not d:
            return None, (jsonify({"error": "ERR_NOT_SETUP"}), 400)
        return d, None

    def _check_csrf():
        """Return None if the CSRF token is valid, or an error response tuple."""
        token = request.headers.get('X-CSRF-Token', '')
        if not secrets.compare_digest(token, _csrf_token):
            return jsonify({"error": "ERR_CSRF"}), 403
        return None

    def _hosts_dir_name(nixos_dir: str) -> str:
        """Configured hosts directory name (config.json hosts_dir, default 'hosts')."""
        cfg = config_manager.load_config_settings(nixos_dir)
        return (cfg.get("hosts_dir") or "hosts").strip() or "hosts"

    def _path_inside(child: Path, root: Path) -> bool:
        """True when child (resolved) lies inside root (resolved)."""
        try:
            child.resolve().relative_to(root.resolve())
            return True
        except ValueError:
            return False

    def _reimport_flake(nixos_dir: str, data: dict) -> None:
        """Parse an imported flake.nix, merge its fields, regenerate it cleanly.
        A flake.nix NiCo cannot represent is left untouched (core.reimport_flake)."""
        _reimport_flake_core(nixos_dir, data)

    def _safe_import_dest(root: Path, rel_name: str) -> "Path | None":
        """Resolve rel_name below root; None when it would escape (zip-slip)
        or contains hidden path segments (.git, .direnv, …)."""
        if not rel_name or Path(rel_name).is_absolute():
            return None
        if any(part.startswith('.') for part in Path(rel_name).parts):
            return None
        dest = (root / rel_name).resolve()
        try:
            dest.relative_to(root.resolve())
        except ValueError:
            return None
        return dest

    # ------------------------------------------------------------------ routes

    # Cache-buster: changes every server restart so browsers always reload static files
    _static_v = secrets.token_hex(6)

    @app.route("/")
    def index():
        from flask import make_response
        if ui == "terminal":
            import html as _html
            lang = str(config_manager.get_app_settings().get("language") or "en")
            title, text = _TERMINAL_PAGE.get(lang, _TERMINAL_PAGE["en"])
            page = ("<!DOCTYPE html><html><head><meta charset='utf-8'>"
                    f"<title>{_html.escape(title)}</title><style>{_load_theme_css(_DEFAULT_THEME)}"
                    "body{font-family:sans-serif;background:var(--base);color:var(--text);"
                    "display:flex;align-items:center;justify-content:center;height:90vh}"
                    "div{max-width:34em;line-height:1.5}</style></head><body><div>"
                    f"<h2>{_html.escape(title)}</h2><p>{_html.escape(text)}</p>"
                    "</div></body></html>")
            r = make_response(page)
            r.headers["Cache-Control"] = "no-store"
            return r
        _theme = config_manager.get_app_settings().get("theme", _DEFAULT_THEME)
        r = make_response(render_template(
            "index.html",
            csrf_token=_csrf_token,
            home_dir=str(Path.home()),
            static_v=_static_v,
            theme_style=_load_theme_css(_theme),
            # Settings rows built from nico/settings_spec.py; German texts
            # as first paint, i18n replaces them as everywhere else.
            settings_by_key=settings_spec.BY_KEY,
            de=_DE_TEXTS,
        ))
        r.headers["Cache-Control"] = "no-store"
        return r

    @app.route("/api/themes")
    def available_themes():
        """Return list of available themes (scanned from static/themes/)."""
        themes = []
        for toml_path in sorted(_THEMES_DIR.glob("*/theme.toml")):
            try:
                with open(toml_path, "rb") as f:  # outside-config
                    data = tomllib.load(f)
                themes.append({"id": toml_path.parent.name, "name": data.get("name", toml_path.parent.name)})
            except Exception:
                pass
        return jsonify(themes)

    @app.route("/api/langs")
    def available_langs():
        """Return sorted list of available language codes (scanned from static/lang/)."""
        lang_dir = Path(__file__).parent / "static" / "lang"
        codes = sorted(p.stem for p in lang_dir.glob("*.json"))
        return jsonify(codes)

    @app.route("/api/nixos/channels")
    def nixos_channels():
        """Return current NixOS flake channels with a local fallback.
        The network only with the user's release (hostread.NET_CHANNELS);
        without it the built-in list, source "off"."""
        from . import hostread
        if not hostread.allowed(hostread.NET_CHANNELS):
            return jsonify({"channels": list(_FALLBACK_NIXOS_CHANNELS), "source": "off"})
        channels, source = _fetch_nixos_channels()
        return jsonify({"channels": channels, "source": source})

    @app.route("/api/status")
    def status():
        nixos_dir = _nixos_dir()
        if nixos_dir and Path(nixos_dir).is_dir():
            p = Path(nixos_dir)
            has_config = (p / "configuration.nix").exists() or (p / "flake.nix").exists()
            app_s = config_manager.get_app_settings()
            return jsonify({
                "setup_complete":    True,
                "needs_import":      not has_config,
                "nixos_config_dir":  nixos_dir,
                # Own config or another one (Config-Verwaltung, 2026-12-23).
                "own_config":        config_manager.active_is_own(),
                "config_name":       p.name,
                "git_sync":          app_s.get("git_sync", True),
                "git_status_only":   app_s.get("git_status_only", False),
                "root_fstype":       _root_fstype(),
                "running_host":      validator.running_host(),
                "version":           get_version(),
                "revision":          get_revision(),
                "instance":          _INSTANCE,
            })
        return jsonify({"setup_complete": False, "version": get_version(),
                        "revision": get_revision(), "instance": _INSTANCE})

    # Write guard for configs from a newer NiCo: the user may override, but not
    # by accident.  Cached because it reads every .nix file in the config.
    _format_state: dict = {"dir": None, "at": 0.0, "too_new": [], "override": False}

    def _format_too_new() -> list:
        import time
        nixos_dir = _nixos_dir()
        if nixos_dir != _format_state["dir"]:
            _format_state.update(dir=nixos_dir, at=0.0, too_new=[], override=False)
        if time.monotonic() - _format_state["at"] < 10.0:
            return _format_state["too_new"]
        from .brix import FILE_FORMAT, SUPPORTED_FORMATS
        from .core import get_file_format

        from . import configfiles
        found = []
        if nixos_dir and Path(nixos_dir).is_dir():
            # The config's own files only: a symlink out of it was read here,
            # and a file elsewhere could lock writing for this config
            # (revision 2026-11-25, S2).
            for _rel, path in configfiles.scan(nixos_dir).files:
                try:
                    fmt = get_file_format(configfiles.read_text(path))
                except Exception:
                    continue
                if fmt not in SUPPORTED_FORMATS and fmt > FILE_FORMAT:
                    found.append({"file": _rel, "format": fmt})
        _format_state.update(at=time.monotonic(), too_new=found)
        return found

    _FORMAT_GUARD_EXEMPT = {
        "/api/format/check", "/api/format/proceed", "/api/format/safety-commit",
        "/api/shutdown", "/api/restart", "/api/config/move", "/api/config/path",
        "/api/status", "/api/sections",
        "/api/app/settings",
    }

    @app.before_request
    def _write_guard():
        """Every write to the config is counted from its start to its end,
        and an action that needs the config alone waits for them
        (writeguard.py, Paket C of the Codex re-check 2026-11-26). Until
        then only the move refused writes, and only on arrival: a save
        already past that check wrote into the old place after the copy was
        verified, and the move deleted it.

        Applied here to every request, so a new route is covered without
        anyone remembering it; which route is what stands in writeguard.
        A request without a valid token claims nothing - the route refuses
        it anyway, and it must not hold the config meanwhile."""
        from . import writeguard
        from .routes import rebuild as _rb
        token_ok = secrets.compare_digest(request.headers.get("X-CSRF-Token", ""), _csrf_token)
        rule = request.url_rule.rule if request.url_rule is not None else None
        claim = writeguard.classify(rule, request.method, token_ok) if token_ok else None
        if claim == "shared":
            busy = writeguard.enter_shared()
            if busy:
                return jsonify({"success": False, "error": busy}), 409
            g.write_claim = "shared"
        elif claim == "exclusive":
            kind = writeguard.EXCLUSIVE[rule]
            # Move and restart take the job reservation in their route;
            # the other actions are kept apart from config-reading jobs here.
            if kind not in ("move", "restart", "shutdown"):
                busy = _rb.reserve_config_action(kind)
                if busy:
                    return jsonify({"success": False, "error": busy}), 409
                g.config_action = True
            busy = writeguard.enter_exclusive(kind)
            if busy:
                if g.pop("config_action", None):
                    _rb.release_config_action()
                return jsonify({"success": False, "error": busy}), 409
            g.write_claim = "exclusive"
        return None

    @app.teardown_request
    def _write_guard_end(_exc=None):
        from . import writeguard
        from .routes import rebuild as _rb
        claim = g.pop("write_claim", None)
        if claim == "shared":
            writeguard.leave_shared()
        elif claim == "exclusive" and not g.pop("write_keep", False):
            # A successful restart keeps the config held: this process ends,
            # nothing may write in between.
            writeguard.leave_exclusive()
        if g.pop("config_action", None):
            _rb.release_config_action()

    @app.before_request
    def _format_guard():
        if request.method not in ("POST", "PUT", "DELETE"):
            return None
        # The override belongs to one config directory. Checked before it:
        # after a switch it outlived the directory it was given for, because
        # only _format_too_new() resets it (revision 2026-11-18, finding 8).
        if _nixos_dir() != _format_state["dir"]:
            _format_state.update(dir=_nixos_dir(), at=0.0, too_new=[], override=False)
        if request.path in _FORMAT_GUARD_EXEMPT or _format_state["override"]:
            return None
        if not request.path.startswith("/api/"):
            return None
        too_new = _format_too_new()
        if not too_new:
            return None
        return jsonify({"success": False, "error": "ERR_FORMAT_TOO_NEW",
                        "too_new": too_new}), 409

    @app.route("/api/format/proceed", methods=["POST"])
    def format_proceed():
        """User decided to edit anyway – unlock writes for this NiCo run."""
        if err := _check_csrf(): return err
        _format_state["override"] = True
        return jsonify({"ok": True})

    @app.route("/api/format/check")
    def format_check():
        """
        Highest file format found in the config, and whether this NiCo knows it.

        A file written by a newer NiCo can only be reordered by this one, never
        destroyed – unrecognised content is preserved as a brick.  So the answer
        is a warning the user may override, not a lock.
        """
        from .brix import FILE_FORMAT, SUPPORTED_FORMATS
        from .core import get_file_format

        from . import configfiles
        nixos_dir = _nixos_dir()
        newest, files = FILE_FORMAT, []
        if nixos_dir and Path(nixos_dir).is_dir():
            # The config's own files (revision 2026-11-25, S2).
            for rel, path in configfiles.scan(nixos_dir).files:
                try:
                    fmt = get_file_format(configfiles.read_text(path))
                except Exception:
                    continue
                if fmt not in SUPPORTED_FORMATS and fmt > FILE_FORMAT:
                    files.append({"file": rel, "format": fmt})
                    newest = max(newest, fmt)
        return jsonify({
            "known":   FILE_FORMAT,
            "newest":  newest,
            "too_new": files,
        })

    @app.route("/api/format/safety-commit", methods=["POST"])
    def format_safety_commit():
        """Safety commit before editing a config written by a newer NiCo."""
        if err := _check_csrf(): return err
        nixos_dir = _nixos_dir()
        if not nixos_dir:
            return jsonify({"success": False, "message": "ERR_NO_DIR"}), 400
        ok, message, skipped = git_manager.auto_commit(
            nixos_dir, "NiCo: backup before editing with an older NiCo")
        return jsonify({"success": ok, "message": message, "skipped": skipped})

    @app.route("/api/sections")
    def sections():
        """Section table (code, English file label, i18n key) – single source."""
        from .brix import sections_for_frontend
        return jsonify(sections_for_frontend())

    @app.route("/api/settings/dir")
    def settings_dir():
        """Return the current NixOS config directory."""
        return jsonify({"dir": _nixos_dir() or ""})

    @app.route("/api/setup", methods=["POST"])
    def setup():
        if err := _check_csrf(): return err

        data = request.get_json(silent=True) or {}
        raw = data.get("nixos_config_dir", "").strip()
        create_if_missing = bool(data.get("create_if_missing", False))
        # "Set up another config" (Config-Verwaltung, Martin 2026-12-23): it
        # joins the list as another config; the own one stays this machine's.
        add_other = data.get("add_other") is True

        path, path_err = _validate_user_path(raw)
        if path_err:
            return jsonify({"error": path_err}), 400

        dir_created = False
        if not path.exists():
            if not create_if_missing:
                return jsonify({"needs_confirmation": True, "path": str(path)})
            try:
                path.mkdir(parents=True)
                dir_created = True
            except OSError:
                return jsonify({"error": "ERR_DIR_CREATE"}), 400
        elif not path.is_dir():
            return jsonify({"error": "ERR_NOT_A_DIR"}), 400

        config_manager.init_nico_dir(str(path))
        config_manager.migrate_nico_json(str(path))  # Migrate old nico.json → config.json
        config_manager.register_config(str(path), own=not add_other)

        # Auto-copy hardware-configuration.nix from /etc/nixos/ if available
        hw_copied = False
        hw_src    = Path("/etc/nixos/hardware-configuration.nix")
        hw_dst    = path / "hardware-configuration.nix"
        # Copy only if source exists and destination doesn't (never overwrite),
        # and only with the release to read this machine's hardware
        # (hostread.py) – otherwise the hardware check offers it later.
        from . import hostread
        # Not for another config: this machine's disks are not its business.
        if (not add_other and hostread.allowed(hostread.HARDWARE)
                and hw_src.is_file() and not hw_dst.exists()):
            try:
                import shutil as _shutil
                # copy2 writes through a link at the target, a dangling
                # one included (finding 06).
                configfiles.refuse_link_out(hw_dst)
                _shutil.copy2(hw_src, hw_dst)
                hw_copied = True
            except OSError:
                pass  # permission denied or other OS error – silently skip

        # Ensure git repo exists – init if missing (best-effort, silently skip if git unavailable)
        try:
            # init_repo refuses a directory inside a larger repository
            # (git_manager.inside_other_repo); nothing is created there.
            if not git_manager.is_git_repo(str(path)):
                git_manager.init_repo(str(path))
        except Exception:
            pass

        return jsonify({
            "success":          True,
            "nixos_config_dir": str(path),
            "hw_copied":        hw_copied,
            "hw_present":       hw_dst.exists(),
            "dir_created":      dir_created,
        })

    @app.route("/api/fs/ls")
    def fs_ls():
        """Return subdirectories of a given path for the directory browser."""
        raw = request.args.get("path", str(Path.home()))
        try:
            p = Path(raw).expanduser().resolve()
        except Exception:
            return jsonify({"error": "ERR_INVALID_PATH"}), 400
        if not p.is_dir():
            # Try parent so the browser can still navigate
            p = p.parent
        try:
            dirs = sorted(
                entry.name for entry in p.iterdir() if entry.is_dir()
            )
        except PermissionError:
            dirs = []
        parent = str(p.parent) if p != p.parent else None
        out = {"path": str(p), "parent": parent, "dirs": dirs}
        # files=zip / files=json: those files too (NiCo Terminal's file
        # picker; the browser has its own).
        ext = {"zip": ".zip", "json": ".json"}.get(request.args.get("files", ""))
        if ext:
            try:
                out["files"] = sorted(e.name for e in p.iterdir()
                                      if e.is_file() and e.name.lower().endswith(ext))
            except PermissionError:
                out["files"] = []
        return jsonify(out)

    # ------------------------------------------------------------------- help

    @app.route("/help")
    def help_page():
        languages = ("de", "en", "es", "fr", "ja", "ru", "zh")
        lang = request.args.get("lang")
        if lang not in languages:
            lang = config_manager.get_app_settings().get("language")
        if lang not in languages:
            lang = "de"
        if not (Path(app.root_path) / "templates" / "help" / f"{lang}.html").is_file():
            lang = "en"
        return render_template("help.html", lang=lang, languages=languages)

    # ----------------------------------------------------- domain route modules

    routes.register_all(app, {
        "check_csrf":          _check_csrf,
        "require_setup":       _require_setup,
        "nixos_dir":           _nixos_dir,
        "hosts_dir_name":      _hosts_dir_name,
        "path_inside":         _path_inside,
        "apply_import_result": _apply_import_result_core,
        "reimport_flake":      _reimport_flake,
        "safe_import_dest":    _safe_import_dest,
        "sudo_nonces":         _sudo_nonces,
        "time_mod":            _time_mod,
        "csrf_token":          _csrf_token,
    })

    @app.route("/api/shutdown/check")
    def shutdown_check():
        """Would quitting be refused for a running job? Asked by the page
        before it saves and offers the upload, so it does not do both and
        then stay open. Only looks: takes and stops nothing."""
        from .routes.rebuild import busy_code
        return jsonify({"busy": busy_code()})

    @app.route("/api/page/state", methods=["POST"])
    def page_state():
        """A page reports whether it has unsaved changes (see _pages)."""
        if err := _check_csrf(): return err
        import time
        tab = request.headers.get("X-NiCo-Tab", "")[:64]
        data = request.get_json(silent=True) or {}
        if tab:
            with _pages_lock:
                if data.get("closed"):
                    _pages.pop(tab, None)
                else:
                    waiting = data.get("waiting")
                    waiting = waiting if waiting in ("sudo", "question") else ""
                    _pages[tab] = (bool(data.get("dirty")), time.monotonic(), waiting)
        return jsonify({"ok": True, "quitting": _quit_at is not None})

    @app.route("/api/shutdown", methods=["POST"])
    def shutdown():
        if err := _check_csrf(): return err
        # From the tray (NiCo Tray): no page saved first, so unsaved changes
        # in an open page would be lost. The quit button in the page saves
        # its own and is not asked.
        # NiCo Terminal taking over a browser NiCo (2026-12-25): the same.
        if request.args.get("from") in ("tray", "terminal") and unsaved_pages():
            return jsonify({"error": "ERR_TRAY_UNSAVED"}), 409
        # The write guard has waited for running writes and refused this
        # while an import or restore held the config (writeguard, finding
        # 07). Held until the exit: nothing may start writing in between.
        # A running job is refused too, like the restart does: quitting cut
        # the pipe to a running nixos-rebuild, which may stop it half way
        # (VM test 2026-12-20 - the changelog promised this, the code did
        # not check). Not given back on success: this process ends.
        from .routes.rebuild import reserve
        busy = reserve("shutdown")
        if busy:
            return jsonify({"error": busy}), 409
        # Tell the open pages first (_quit_after_pages); the page that asked
        # shows its own notice and is not waited for.
        global _quit_at
        import time
        with _pages_lock:
            _pages.pop(request.headers.get("X-NiCo-Tab", ""), None)
        _quit_at = time.monotonic()
        threading.Thread(target=_quit_after_pages, daemon=True).start()
        g.write_keep = True
        return jsonify({"ok": True})

    @app.route("/api/config/move", methods=["POST"])
    def move_config():
        """Move the config directory (nico/configmove.py) and point the app
        settings to the new place. The browser has saved before calling.
        `symlink_old`: /etc/nixos pointed to the old place – the window offers
        to switch it."""
        if err := _check_csrf(): return err
        from . import configmove
        from .routes.rebuild import release, reserve
        old = _nixos_dir()
        if not old or not Path(old).is_dir():
            return jsonify({"error": "ERR_NOT_SETUP"}), 400
        # First step, before anything moves: not next to a rebuild that is
        # still being prepared, a dry run, an update … (revision 2026-11-25,
        # F6). Held for the whole move.
        busy = reserve("move")
        if busy:
            return jsonify({"error": busy}), 409
        try:
            raw = str((request.get_json(silent=True) or {}).get("target", "")).strip()
            target, path_err = _validate_user_path(raw)
            if path_err:
                return jsonify({"error": path_err}), 400
            err, source_left = configmove.move(Path(old), target)
            if err:
                return jsonify({"error": err}), 400
            new = str(target.resolve())
            # Pointed to the new place at once, so nothing writes into the
            # old one that is gone - but the window after the move decides
            # (F5, Martin 2026-11-26: new place, another path, or none).
            # A failed save no longer ends in a 500 with the config moved
            # and nobody told where (revision 2026-11-25, F5).
            try:
                config_manager.save_app_settings({"nixos_config_dir": new})
                config_manager.replace_config_path(str(Path(old)), new)
                path_saved = True
            except OSError:
                path_saved = False
            return jsonify({"success": True, "target": new, "old": str(Path(old)),
                            "source_left": source_left, "path_saved": path_saved,
                            "symlink_old": configmove.symlink_pointed_to(Path(old))})
        finally:
            release()

    @app.route("/api/config/path", methods=["POST"])
    def set_config_path():
        """Only point NiCo to a config directory - the choice after a move
        (F5): the new place, another existing directory, or "" to start the
        setup again. Unlike /api/setup nothing is created there: no
        config.json, no versioning, no hardware file - a moved config is
        complete as it is."""
        if err := _check_csrf(): return err
        raw = str((request.get_json(silent=True) or {}).get("path", "")).strip()
        if raw:
            path, path_err = _validate_user_path(raw)
            if path_err:
                return jsonify({"error": path_err}), 400
            if not path.is_dir():
                return jsonify({"error": "ERR_NOT_A_DIR"}), 400
            value = str(path.resolve())
        else:
            value = ""
        try:
            config_manager.save_app_settings({"nixos_config_dir": value})
        except OSError:
            return jsonify({"error": "ERR_PATH_SAVE"}), 500
        return jsonify({"success": True, "path": value})

    @app.route("/api/restart", methods=["POST"])
    def restart():
        """Start a new NiCo on this port and exit (nico/restart.py). The
        browser has saved before calling; the tab reloads once /api/status
        answers with another instance."""
        if err := _check_csrf(): return err
        from . import restart as _restart
        from .routes.rebuild import release, reserve
        # Reserved like a rebuild (revision 2026-11-25, F6) and not given
        # back on success: this process ends, nothing may start in between.
        busy = reserve("restart")
        if busy:
            return jsonify({"error": busy}), 409
        try:
            port = int(request.environ.get("SERVER_PORT", ""))
        except ValueError:
            release()
            return jsonify({"error": "ERR_RESTART_FAILED"}), 500
        try:
            _restart.spawn(port)
        except OSError:
            release()
            return jsonify({"error": "ERR_RESTART_FAILED"}), 500
        threading.Thread(target=_exit_soon, daemon=True).start()
        g.write_keep = True       # the config stays held until the exit (writeguard)
        return jsonify({"ok": True, "instance": _INSTANCE})

    return app
