"""NiCo Tray – the tray satellite of NiCo (manifest 0.31.0, point 3, N1).

Shows whether NiCo runs, opens it with one click (starting it first when
needed) and quits it without a browser - "browser closed, is NiCo still
running?" (Martin, 2026-12-19). A satellite, never on its own: no settings of
its own, NiCo's language, NiCo's code (same package, command `nico-tray`).

Kept apart from the D-Bus part (dbus_tray.py) so the logic runs in tests
without a session bus: status(), menu_items(), texts().
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

from .. import config_manager, instance

HOST = "127.0.0.1"
BUS_NAME = "io.github.dspayrer6.NiCoTray"   # one tray per session
POLL_SECONDS = 2.0

# Menu item ids (dbusmenu); 0 is the root. M_JOB: the running or failed run
# (N2), shown only then.
M_STATUS, M_SEP1, M_OPEN, M_QUIT_NICO, M_SEP2, M_QUIT, M_JOB = 1, 2, 3, 4, 5, 6, 7

LANG_DIR = Path(__file__).resolve().parent.parent / "static" / "lang"


def texts() -> dict:
    """The interface texts in NiCo's language, English as the fallback for a
    missing file (a missing key cannot happen: test_lang_integrity)."""
    lang = str(config_manager.get_app_settings().get("language") or "en")
    if not re.fullmatch(r"[a-z]{2}", lang) or not (LANG_DIR / f"{lang}.json").is_file():
        lang = "en"
    return json.loads((LANG_DIR / f"{lang}.json").read_text(encoding="utf-8"))  # outside-config


def t(tx: dict, key: str, *args) -> str:
    s = str(tx.get(key, key))
    for i, a in enumerate(args):
        s = s.replace("{" + str(i) + "}", str(a))
    return s


def status() -> dict | None:
    """The running NiCo ({"pid", "port", "version"}) or None."""
    return instance.read()


def status_line(tx: dict, st: dict | None) -> str:
    return (t(tx, "tray.statusRunning", st["version"]) if st
            else t(tx, "tray.statusStopped"))


def menu_items(tx: dict, st: dict | None, job_line: str | None = None) -> list[tuple[int, dict]]:
    items = [(M_STATUS, {"label": ("s", status_line(tx, st)), "enabled": ("b", False)})]
    if job_line:
        items.append((M_JOB, {"label": ("s", job_line), "enabled": ("b", False)}))
    return items + [
        (M_SEP1, {"type": ("s", "separator")}),
        (M_OPEN, {"label": ("s", t(tx, "tray.open"))}),
        (M_QUIT_NICO, {"label": ("s", t(tx, "tray.quitNico")), "enabled": ("b", st is not None)}),
        (M_SEP2, {"type": ("s", "separator")}),
        (M_QUIT, {"label": ("s", t(tx, "tray.quit"))}),
    ]


def _csrf_token(port: int) -> str | None:
    try:
        with urllib.request.urlopen(f"http://{HOST}:{port}/", timeout=3) as r:
            page = r.read().decode("utf-8", "replace")
    except (urllib.error.URLError, OSError):
        return None
    m = re.search(r'<meta name="csrf-token" content="([^"]+)"', page)
    return m.group(1) if m else None


def quit_nico(port: int) -> str | None:
    """Ask NiCo to end. None when it ends, otherwise the error code it gave
    (a running rebuild …) or ERR_TRAY_NO_ANSWER."""
    token = _csrf_token(port)
    if not token:
        return "ERR_TRAY_NO_ANSWER"
    req = urllib.request.Request(f"http://{HOST}:{port}/api/shutdown?from=tray",
                                 method="POST", data=b"",
                                 headers={"X-CSRF-Token": token})
    try:
        with urllib.request.urlopen(req, timeout=10):
            return None
    except urllib.error.HTTPError as e:
        try:
            return str(json.loads(e.read().decode("utf-8")).get("error") or "ERR_TRAY_NO_ANSWER")
        except ValueError:
            return "ERR_TRAY_NO_ANSWER"
    except (urllib.error.URLError, OSError):
        return "ERR_TRAY_NO_ANSWER"


def open_nico(st: dict | None) -> bool:
    """Open NiCo in the browser; start it first when it is not running (it
    opens the browser itself then). True when NiCo was started."""
    if st:
        webbrowser.open(f"http://{HOST}:{st['port']}")
        return False
    # Same Python, same environment as this tray: the package wrapper sets
    # PYTHONPATH and the grammar path for both commands.
    subprocess.Popen([sys.executable, "-m", "nico.main"], start_new_session=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL)
    return True


class TrayApp:
    def __init__(self):
        from .dbus_tray import Tray
        from .icon import Icons
        self.tx = texts()
        self.tray = Tray("nico-tray", t(self.tx, "tray.title"),
                         on_activate=self.show, on_click=self.click,
                         on_no_tray=self.no_tray, icons=Icons())
        self.st: dict | None = None
        self._since_poll = POLL_SECONDS
        from .state import Watch
        self.watch = Watch(lambda key, *a: t(self.tx, key, *a))
        self.view = None
        self._blink_on = False

    def refresh(self) -> None:
        from .state import fetch_status, upgrade_state
        self.st = status()
        job, precheck, waiting = fetch_status(self.st["port"]) if self.st else (None, False, "")
        self.view = self.watch.update(self.st is not None, job, upgrade_state(), precheck, waiting)
        title = t(self.tx, "tray.title")
        for note in self.view.notes:
            self.tray.notify(title, note)
        lines = [status_line(self.tx, self.st)] + ([self.view.line] if self.view.line else [])
        self.tray.set_tooltip(title, "\n".join(lines))
        self.tray.set_menu(menu_items(self.tx, self.st, self.view.line))
        self._show_icon()

    def _show_icon(self) -> None:
        # Blinking: the N in its colour and in blink_color in turn - "white"
        # is the icon unchanged ("dot"), "red" while NiCo waits for the user.
        v = self.view
        if v.blink and self._blink_on:
            if v.blink_color == "white":
                self.tray.set_icon(v.color, dot=True)
            else:
                self.tray.set_icon(v.blink_color)
        else:
            self.tray.set_icon(v.color)

    def tick(self) -> None:
        self._since_poll += 0.7
        self._blink_on = not self._blink_on
        if self._since_poll >= POLL_SECONDS:
            self._since_poll = 0.0
            self.refresh()
        elif self.view and self.view.blink:
            self._show_icon()

    def show(self) -> None:
        if open_nico(status()):
            self.tray.notify(t(self.tx, "tray.title"), t(self.tx, "tray.starting"))

    def click(self, item: int) -> None:
        if item == M_OPEN:
            self.show()
        elif item == M_QUIT_NICO:
            st = status()
            if not st:
                return
            err = quit_nico(st["port"])
            if err:
                reason = t(self.tx, "errors." + err) if ("errors." + err) in self.tx else err
                self.tray.notify(t(self.tx, "tray.title"), t(self.tx, "tray.quitRefused", reason))
            self._since_poll = POLL_SECONDS          # show the new state soon
        elif item == M_QUIT:
            self.tray.stop()

    def no_tray(self) -> None:
        print(t(self.tx, "tray.noTray"), file=sys.stderr)
        self.tray.notify(t(self.tx, "tray.title"), t(self.tx, "tray.noTray"))
        self.tray.stop()

    def run(self) -> int:
        if not self.tray.claim(BUS_NAME):
            print(t(self.tx, "tray.alreadyRunning"), file=sys.stderr)
            return 0
        self.refresh()
        self.tray.run(self.tick, 0.7)
        return 0


def main() -> int:
    try:
        return TrayApp().run()
    except KeyboardInterrupt:
        return 0
