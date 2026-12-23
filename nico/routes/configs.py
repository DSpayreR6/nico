"""Config-Verwaltung: several configs on one machine (Martin, 2026-12-23).

The own config is the one this machine is built from; the others are
configs NiCo opens for someone else. The list and the roles live in the app
settings (config_manager). Opening another config only changes which one is
open - the page reloads and runs its start checks for it. What concerns
this machine stays with the own config and is refused for the others in the
routes that do it (ERR_NOT_OWN_CONFIG).
"""

from pathlib import Path

from flask import jsonify, request

from .. import config_manager, hardware, hostread

ERR_NOT_OWN = "ERR_NOT_OWN_CONFIG"


def not_own_error():
    """The answer for an action that only the own config may take, or None."""
    if config_manager.active_is_own():
        return None
    return jsonify({"error": ERR_NOT_OWN}), 409


def _known(path: str) -> str | None:
    """The listed entry for `path`, or None - only listed configs are opened."""
    want = config_manager._norm(path)
    for e in config_manager.list_configs()["configs"]:
        if config_manager._norm(e["path"]) == want:
            return e["path"]
    return None


def register(app, ctx):
    _check_csrf = ctx["check_csrf"]

    @app.route("/api/configs")
    def configs_list():
        return jsonify(config_manager.list_configs())

    @app.route("/api/configs/switch", methods=["POST"])
    def configs_switch():
        """Open another listed config. Refused while a rebuild, update or
        another config action runs: they belong to the config that is open."""
        if err := _check_csrf(): return err
        path = _known(str((request.get_json(silent=True) or {}).get("path", "")))
        if not path:
            return jsonify({"error": "ERR_UNKNOWN_CONFIG"}), 400
        if not Path(path).is_dir():
            return jsonify({"error": "ERR_NOT_A_DIR"}), 400
        from .rebuild import release, reserve
        busy = reserve("move")
        if busy:
            return jsonify({"error": busy}), 409
        try:
            config_manager.save_app_settings({"nixos_config_dir": path})
        except OSError:
            return jsonify({"error": "ERR_PATH_SAVE"}), 500
        finally:
            release()
        return jsonify({"success": True, "path": path,
                        "own": config_manager.active_is_own()})

    @app.route("/api/configs/remove", methods=["POST"])
    def configs_remove():
        """Take a config off the list. No file is touched. Not the own one
        and not the open one."""
        if err := _check_csrf(): return err
        path = _known(str((request.get_json(silent=True) or {}).get("path", "")))
        if not path:
            return jsonify({"error": "ERR_UNKNOWN_CONFIG"}), 400
        st = config_manager.list_configs()
        norm = config_manager._norm
        if (st["own"] and norm(path) == norm(st["own"])) or norm(path) == norm(st["active"]):
            return jsonify({"error": "ERR_CONFIG_IN_USE"}), 409
        config_manager.forget_config(path)
        return jsonify({"success": True})

    @app.route("/api/configs/make-own", methods=["POST"])
    def configs_make_own():
        """Make the open config this machine's own. Only when it fits this
        machine: the hardware check has to be released and settled - the
        same question as before a rebuild, asked by the page first."""
        if err := _check_csrf(): return err
        active = config_manager.get_nixos_config_dir()
        if not active:
            return jsonify({"error": "ERR_NOT_CONFIGURED"}), 400
        if config_manager.active_is_own():
            return jsonify({"success": True, "unchanged": True})
        if not hostread.allowed(hostread.HARDWARE):
            return jsonify({"error": hostread.ERR_OFF}), 403
        if hardware.inspect(active).blocking:
            return jsonify({"error": "ERR_HARDWARE_NOT_SETTLED"}), 409
        config_manager.register_config(active, own=True)
        return jsonify({"success": True})
