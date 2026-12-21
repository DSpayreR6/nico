"""Updates from the Git remote (manifest 0.31.0, part 2).

What a machine needs before NiCo Tray can update it: nixos-upgrade.service
builds /etc/nixos (generator.auto_upgrade_lines), so /etc/nixos has to lead
to the config directory; and there has to be a remote to fetch from. The
panel shows what is missing, NiCo Tray refuses with the same reasons.
"""
from __future__ import annotations

from pathlib import Path

ETC_NIXOS = Path("/etc/nixos")


def missing(nixos_dir: str) -> list[str]:
    """"etc_nixos" and/or "remote"; empty when the update can work."""
    from . import git_manager
    out = []
    try:
        same = ETC_NIXOS.resolve() == Path(nixos_dir).resolve()
    except OSError:
        same = False
    if not same:
        out.append("etc_nixos")
    if not (git_manager.is_git_repo(nixos_dir)
            and git_manager._get_primary_remote_name(nixos_dir)):
        out.append("remote")
    return out


# ── When NiCo Tray looks for updates, per machine (N5) ───────────────────────
# Martin 2026-12-20: every machine decides for itself; the panel switch (a .nix
# setting) only builds the service. Kept in the app settings of this machine
# as {"<host>": mode} (Martin 2026-12-21; until then in config.json, which
# made every change an upload and a fetch on the other machine).
MODES = ("click", "ask", "auto")
DEFAULT_MODE = "ask"


def _stored() -> dict:
    from . import config_manager
    stored = config_manager.get_app_settings().get("auto_update_mode")
    return dict(stored) if isinstance(stored, dict) else {}


def mode(nixos_dir: str, host: str) -> str:
    """"click": only on the menu item; "ask": at login, then Install/Later;
    "auto": at login, installed without asking. `nixos_dir` only for a value
    still in an old config.json."""
    from . import config_manager
    value = _stored().get(host)
    if value is None:
        legacy = config_manager.load_config_settings(nixos_dir).get("auto_update_mode")
        value = legacy.get(host) if isinstance(legacy, dict) else None
    return value if value in MODES else DEFAULT_MODE


def set_mode(nixos_dir: str, host: str, value: str) -> None:
    from . import config_manager, outside
    if value not in MODES:
        raise ValueError(value)
    with outside.path_lock(config_manager.APP_SETTINGS_FILE):
        modes = _stored()
        modes[host] = value
        config_manager.save_app_settings({"auto_update_mode": modes})


def adopt_legacy(legacy: dict) -> None:
    """config.json is about to lose its old auto_update_mode: keep the value
    of this machine, unless this machine has set one of its own already."""
    from . import config_manager, outside, validator
    host = validator.running_host()
    value = legacy.get(host)
    if value not in MODES:
        return
    with outside.path_lock(config_manager.APP_SETTINGS_FILE):
        modes = _stored()
        if host not in modes:
            modes[host] = value
            config_manager.save_app_settings({"auto_update_mode": modes})
