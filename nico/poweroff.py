"""Shutting down while a rebuild runs (manifest N5b, Martin 2026-12-21).

Two parts:

  * Inhibitor - while NiCo or NiCo Tray builds, a "block" lock against
    shutting down at systemd-logind. The desktop names its reason when the
    user shuts down anyway, and lets them go on. Suspend stays allowed: the
    build continues after waking up.

  * power_off() - after a rebuild, when the user asked for it. Through the
    session manager of the desktop, not `shutdown`/logind: then programs with
    unsaved documents ask, as when shutting down by hand; one that refuses
    keeps the machine on and nothing is lost (KDE, Martin's laptop
    2026-12-21: Kate and LibreOffice asked, Cancel stopped it). A desktop
    NiCo does not know is not shut down - the caller says so instead.

The commands for the other desktops come from their manuals (research
2026-12-21), checked on KDE only; the rest is in the manifest's collective
test "Andere Desktops".
"""
from __future__ import annotations

import os
import shutil
import subprocess
import threading

# XDG_CURRENT_DESKTOP (lower case, any of its ":"-parts) -> command. Without
# --force the session managers keep the inhibitors of the programs.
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


class Inhibitor:
    """One block lock against shutting down, held while the file descriptor
    logind hands out stays open. Without logind (no system bus, a test)
    nothing is held and nothing breaks."""

    def __init__(self, who: str = "NiCo"):
        self.who = who
        self._fd: int | None = None
        self._lock = threading.Lock()

    @property
    def held(self) -> bool:
        return self._fd is not None

    def acquire(self, why: str) -> bool:
        with self._lock:
            if self._fd is not None:
                return True
            try:
                from jeepney import DBusAddress, new_method_call
                from jeepney.io.blocking import open_dbus_connection
                addr = DBusAddress("/org/freedesktop/login1", bus_name="org.freedesktop.login1",
                                   interface="org.freedesktop.login1.Manager")
                with open_dbus_connection(bus="SYSTEM", enable_fds=True) as conn:
                    reply = conn.send_and_get_reply(
                        new_method_call(addr, "Inhibit", "ssss",
                                        ("shutdown", self.who, why, "block")), timeout=5)
                    fd = reply.body[0]
                    self._fd = fd.to_raw_fd() if hasattr(fd, "to_raw_fd") else int(fd)
            except Exception:
                self._fd = None
                return False
            return True

    def release(self) -> None:
        with self._lock:
            fd, self._fd = self._fd, None
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass


def why_text() -> str:
    """The reason the desktop shows, in NiCo's language."""
    from .tray.app import t, texts
    return t(texts(), "poweroff.inhibitWhy")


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
