"""Shutting down while a rebuild runs (manifest N5b, Martin 2026-12-21).

power_off() - after a rebuild, when the user asked for it. Through the
    session manager of the desktop, not `shutdown`/logind: then programs with
    unsaved documents ask, as when shutting down by hand; one that refuses
    keeps the machine on and nothing is lost (KDE, Martin's laptop
    2026-12-21: Kate and LibreOffice asked, Cancel stopped it). A desktop
    NiCo does not know is not shut down - the caller says so instead.

No lock against shutting down (removed 2026-12-21 after the laptop test):
KDE logs out first and asks logind only afterwards. A "block" lock then
left a black screen without any message - NiCo Tray, which held it, had
ended with the session. Martin: worse than a cut-off build, which NiCo
Tray notices and offers again. Instead the start of an update says "do not
switch off while the icon blinks yellow".

The commands for the other desktops come from their manuals (research
2026-12-21), checked on KDE only; the rest is in the manifest's collective
test "Andere Desktops".
"""
from __future__ import annotations

import os
import shutil
import subprocess

# XDG_CURRENT_DESKTOP (lower case, any of its ":"-parts) -> command. Never
# --force: programs with unsaved documents must be able to ask.
_COMMANDS = {
    "kde":      ["busctl", "--user", "call", "org.kde.Shutdown", "/Shutdown",
                 "org.kde.Shutdown", "logoutAndShutdown"],
    "gnome":    ["gnome-session-quit", "--power-off", "--no-prompt"],
    "xfce":     ["xfce4-session-logout", "--halt"],
    "x-cinnamon": ["cinnamon-session-quit", "--power-off", "--no-prompt"],
    "cinnamon": ["cinnamon-session-quit", "--power-off", "--no-prompt"],
    "mate":     ["mate-session-save", "--shutdown-dialog"],
    "lxqt":     ["lxqt-leave", "--shutdown"],
}


def desktop() -> str:
    """The desktop of this session as XDG_CURRENT_DESKTOP names it."""
    return os.environ.get("XDG_CURRENT_DESKTOP", "") or os.environ.get("DESKTOP_SESSION", "")


def command(name: str | None = None) -> list[str] | None:
    """The command that shuts down through this desktop's session manager,
    None for a desktop NiCo does not know or whose tool is missing."""
    for part in (name if name is not None else desktop()).lower().split(":"):
        cmd = _COMMANDS.get(part.strip())
        if cmd and shutil.which(cmd[0]):
            return cmd
    return None


def power_off() -> str | None:
    """Ask the desktop to shut down. None when asked, otherwise an error
    code: ERR_POWEROFF_DESKTOP (unknown desktop), ERR_POWEROFF_FAILED."""
    cmd = command()
    if cmd is None:
        return "ERR_POWEROFF_DESKTOP"
    try:
        # The session manager may wait for programs to answer: not waited
        # for here (the programs ask, the user decides).
        subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        return "ERR_POWEROFF_FAILED"
    return None


def main() -> int:
    """`python -m nico.poweroff`: the terminal rebuild's "shut down after"
    takes the same way as the button (Martin 2026-12-21)."""
    import sys
    from .tray.app import t, texts
    err = power_off()
    if err:
        print(t(texts(), "poweroff.unknownDesktop", desktop() or "?"), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
