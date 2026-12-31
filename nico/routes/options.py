"""Option list for the info window (optionlist.py, Martin 2026-12-18).

The list is built on request of the interface – in the background, a slow
build with a message at the bottom right – and kept in memory; looking an
option up is then instant. Reading the Nix store for it needs the release
read_host_options (hostread.py), asked once when the text mode or the brick
editor opens.
"""
from pathlib import Path

from flask import jsonify, request

from .. import configfiles
from .. import config_manager, hostread, optionlist


def register(app, ctx):
    _check_csrf    = ctx["check_csrf"]
    _require_setup = ctx["require_setup"]

    def _kind_for(nixos_dir: str, kind: str, file: str) -> str:
        """nixos or hm. 'auto': by the file - a Home Manager file (in the HM
        directory, home.nix, or one that sets home.stateVersion) gets HM's
        options, like the Validator decides (validator._is_home_manager_file)."""
        if kind in optionlist.KINDS:
            return kind
        if not file:
            return "nixos"
        from ..validator import _hm_dir_path, _is_home_manager_file
        root = Path(nixos_dir).resolve()
        try:
            path = (root / file).resolve()
            path.relative_to(root)
        except (ValueError, OSError):
            return "nixos"
        try:
            content = path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""  # link-checked
        except OSError:
            content = ""
        return "hm" if _is_home_manager_file(path, _hm_dir_path(nixos_dir), content) else "nixos"

    def _body():
        return request.get_json(silent=True) or {}

    @app.route("/api/options/state")
    def options_state():
        """Whether the list may be built and whether the one question was
        already answered."""
        settings = config_manager.get_app_settings()
        return jsonify({"allowed": hostread.allowed(hostread.OPTIONS),
                        "asked":   settings.get("options_asked") is True})

    @app.route("/api/options/answer", methods=["POST"])
    def options_answer():
        """The answer to the question: yes switches the release on, no off;
        either way it is not asked again."""
        if err := _check_csrf(): return err
        yes = _body().get("yes") is True
        config_manager.save_app_settings({"read_host_options": yes, "options_asked": True})
        return jsonify({"success": True, "allowed": yes})

    @app.route("/api/options/prepare", methods=["POST"])
    def options_prepare():
        """Build the list (or confirm the one in memory). Slow the first time."""
        if err := _check_csrf(): return err
        nixos_dir, err = _require_setup()
        if err:
            return err
        if not hostread.allowed(hostread.OPTIONS):
            return jsonify({"error": hostread.ERR_OFF}), 403
        body = _body()
        try:
            host = optionlist.pick_host(nixos_dir, str(body.get("host") or ""))
            kind = _kind_for(nixos_dir, str(body.get("kind") or "auto"), str(body.get("file") or ""))
            lst  = (optionlist.current(nixos_dir, host, kind)
                    or optionlist.build(nixos_dir, host, kind))
        except optionlist.OptionListError as e:
            return jsonify({"error": str(e)}), 502
        return jsonify({"success": True, "kind": kind, "host": host, "count": len(lst)})

    @app.route("/api/options/info", methods=["POST"])
    def options_info():
        """The option for an attribute path, or `group` when the path is no
        option but holds some (OptionList.group). `stale`: no list in memory yet –
        the interface starts prepare in the background. An outdated
        list answers while the new one is built (optionlist.current)."""
        if err := _check_csrf(): return err
        nixos_dir, err = _require_setup()
        if err:
            return err
        if not hostread.allowed(hostread.OPTIONS):
            return jsonify({"error": hostread.ERR_OFF}), 403
        body = _body()
        try:
            host = optionlist.pick_host(nixos_dir, str(body.get("host") or ""))
        except optionlist.OptionListError as e:
            return jsonify({"error": str(e)}), 502
        kind = _kind_for(nixos_dir, str(body.get("kind") or "auto"), str(body.get("file") or ""))
        lst = optionlist.current(nixos_dir, host, kind)
        if lst is None:
            return jsonify({"stale": True, "kind": kind})
        path = str(body.get("path") or "")
        opt = lst.lookup(path)
        # Not an option itself: a group of them, when options lie below.
        return jsonify({"stale": False, "kind": kind, "option": opt,
                        "group": None if opt else lst.group(path)})

    @app.route("/api/options/search", methods=["POST"])
    def options_search():
        """Tools → "Optionen durchsuchen": {q, kind, host} → {total, rows}
        with the whole entry of each match (OptionList.search). Same
        release, same list and the same `stale` answer as /info."""
        if err := _check_csrf(): return err
        nixos_dir, err = _require_setup()
        if err:
            return err
        if not hostread.allowed(hostread.OPTIONS):
            return jsonify({"error": hostread.ERR_OFF}), 403
        body = _body()
        kind = "hm" if body.get("kind") == "hm" else "nixos"
        try:
            host = optionlist.pick_host(nixos_dir, str(body.get("host") or ""))
        except optionlist.OptionListError as e:
            return jsonify({"error": str(e)}), 502
        lst = optionlist.current(nixos_dir, host, kind)
        if lst is None:
            return jsonify({"stale": True, "kind": kind, "host": host})
        return jsonify({"stale": False, "kind": kind, "host": host,
                        **lst.search(str(body.get("q") or ""))})

    @app.route("/api/options/complete", methods=["POST"])
    def options_complete():
        """Suggestions while typing (stage 2): the names that can follow
        `prefix.`, starting with `partial` (OptionList.children). Same
        release, same list and the same `stale` answer as /info."""
        if err := _check_csrf(): return err
        nixos_dir, err = _require_setup()
        if err:
            return err
        if not hostread.allowed(hostread.OPTIONS):
            return jsonify({"error": hostread.ERR_OFF}), 403
        body = _body()
        try:
            host = optionlist.pick_host(nixos_dir, str(body.get("host") or ""))
        except optionlist.OptionListError as e:
            return jsonify({"error": str(e)}), 502
        kind = _kind_for(nixos_dir, str(body.get("kind") or "auto"), str(body.get("file") or ""))
        lst = optionlist.current(nixos_dir, host, kind)
        if lst is None:
            return jsonify({"stale": True, "kind": kind})
        return jsonify({"stale": False, "kind": kind,
                        "items": lst.children(str(body.get("prefix") or ""),
                                              str(body.get("partial") or ""))})
