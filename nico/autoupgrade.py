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
