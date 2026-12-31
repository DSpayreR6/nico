"""Opening NiCo in a browser - or, where there is none, in a terminal window.

The one way for the start of `nico`, a second start and NiCo Tray. Python's
webbrowser alone does not know whether a browser exists: it is content with
xdg-open, which nearly every desktop has. On a fresh system without a browser
xdg-open hands the address to whatever opens HTML files, and Kate came up
instead of NiCo (Martin, 2026-12-30). So the desktop is asked first which
program is registered for web addresses (xdg-mime, part of xdg-open's own
package; NiCo reads no file for it).
"""
from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import sys
import webbrowser

# Used directly when the desktop names no program for web addresses although
# one of them is installed - xdg-open would then miss it as well.
_KNOWN = ("firefox", "librewolf", "chromium", "google-chrome-stable", "google-chrome",
          "brave", "vivaldi", "epiphany", "falkon", "konqueror")

# What the terminal needs from this process: gnome-terminal starts its
# windows from a server of its own, which does not have our environment.
_ENV = ("PYTHONPATH", "TREE_SITTER_NIX_GRAMMAR", "NICO_MKPASSWD",
        "XDG_CONFIG_HOME", "XDG_CACHE_HOME")


def graphical(env=None) -> bool:
    env = os.environ if env is None else env
    return bool(env.get("DISPLAY") or env.get("WAYLAND_DISPLAY"))


def _handler() -> bool | None:
    """Is a program registered for web addresses? None: cannot be asked."""
    tool = shutil.which("xdg-mime")
    if not tool:
        return None
    for scheme in ("http", "https"):
        try:
            res = subprocess.run([tool, "query", "default", f"x-scheme-handler/{scheme}"],
                                 capture_output=True, text=True, timeout=10,
                                 stdin=subprocess.DEVNULL)
        except (OSError, subprocess.TimeoutExpired):
            return None
        if res.stdout.strip():
            return True
    return False


def _known() -> str | None:
    return next((p for p in map(shutil.which, _KNOWN) if p), None)


def possible(env=None) -> bool:
    """Can a browser window open here? Not without a graphical session (a
    text console, SSH without a display) - then webbrowser.open would at
    best start a text browser in this window. $BROWSER set by the user is
    taken as a yes: it is their choice."""
    env = os.environ if env is None else env
    if env.get("BROWSER"):
        return True
    if not graphical(env):
        return False
    try:
        webbrowser.get()
    except webbrowser.Error:
        return False
    return _handler() is not False or _known() is not None


def open_url(url: str) -> bool:
    """Open `url` in the browser; without one NiCo Terminal in a window."""
    if not os.environ.get("BROWSER") and graphical():
        if not possible():
            return open_terminal()
        if _handler() is False:
            try:
                subprocess.Popen([_known(), url], start_new_session=True,
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL)
                return True
            except OSError:
                pass
    return webbrowser.open(url)


def terminal_commands(argv: list[str]) -> list[list[str]]:
    """`argv` in a window of each known terminal program, installed or not -
    also for the rebuild in a terminal window (routes/rebuild.py)."""
    return [
        ["konsole", "-e", *argv],
        ["xterm", "-e", *argv],
        ["alacritty", "-e", *argv],
        ["kitty", *argv],
        ["gnome-terminal", "--", *argv],
        ["kgx", "--", *argv],                       # GNOME Console
        ["xfce4-terminal", "-e", shlex.join(argv)],
    ]


def open_terminal() -> bool:
    """NiCo Terminal in a new terminal window; when there is no known
    terminal program either, a desktop message says what is missing."""
    argv = ["env", *(f"{k}={os.environ[k]}" for k in _ENV if os.environ.get(k)),
            sys.executable, "-m", "nico.terminal"]
    for cmd in terminal_commands(argv):
        if shutil.which(cmd[0]):
            try:
                subprocess.Popen(cmd, start_new_session=True, stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return True
            except OSError:
                continue
    _message("start.noBrowserNoTerminal")
    return False


def _message(key: str) -> None:
    """A desktop message in the interface language; also printed."""
    from .terminal import lang
    text = lang.load(lang.choose())[key]
    print(text)
    try:
        from .headline import split
        from jeepney import DBusAddress, new_method_call
        from jeepney.io.blocking import open_dbus_connection
        conn = open_dbus_connection(bus="SESSION")
        try:
            addr = DBusAddress("/org/freedesktop/Notifications",
                               bus_name="org.freedesktop.Notifications",
                               interface="org.freedesktop.Notifications")
            conn.send_and_get_reply(new_method_call(
                addr, "Notify", "susssasa{sv}i",
                ("NiCo", 0, "nico", *split(text), [], {}, 0)), timeout=5)
        finally:
            conn.close()
    except Exception:       # no session bus, no message service: printed only
        pass
