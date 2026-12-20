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
# Martin 2026-12-20: every machine decides for itself, so config.json holds
# {"<host>": mode}; the panel switch (a .nix setting) only builds the service.
MODES = ("click", "ask", "auto")
DEFAULT_MODE = "ask"


def mode(nixos_dir: str, host: str) -> str:
    """"click": only on the menu item; "ask": at login, then Install/Later;
    "auto": at login, installed without asking."""
    from . import config_manager
    stored = config_manager.load_config_settings(nixos_dir).get("auto_update_mode")
    value = stored.get(host) if isinstance(stored, dict) else None
    return value if value in MODES else DEFAULT_MODE


def set_mode(nixos_dir: str, host: str, value: str) -> None:
    from . import config_manager, outside
    if value not in MODES:
        raise ValueError(value)
    # Read, change one host, write as one step: two machines share the file.
    with outside.path_lock(config_manager._config_json(nixos_dir)):
        stored = config_manager.load_config_settings(nixos_dir).get("auto_update_mode")
        modes = dict(stored) if isinstance(stored, dict) else {}
        modes[host] = value
        config_manager.save_config_settings(nixos_dir, {"auto_update_mode": modes})
