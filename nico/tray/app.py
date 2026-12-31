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
import os
import queue
import re
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from .. import config_manager, instance

HOST = "127.0.0.1"
BUS_NAME = "io.github.dspayrer6.NiCoTray"   # one tray per session
POLL_SECONDS = 2.0

# Menu item ids (dbusmenu); 0 is the root. M_JOB: the running or failed run
# (N2), shown only then. M_UPD_*: updates from the remote repository (2b),
# only on a machine that has the service.
M_STATUS, M_SEP1, M_OPEN, M_QUIT_NICO, M_SEP2, M_QUIT, M_JOB = 1, 2, 3, 4, 5, 6, 7
M_UPD_LINE, M_UPD_CHECK, M_UPD_INSTALL, M_SEP3 = 8, 9, 10, 11
M_SWITCH_NOW = 12          # b2: activate what the next start would bring
M_UPD_OFFER = 13           # N5: no service here - "switch it on in NiCo"
M_POWEROFF = 14            # N5b: shut down after the running build
M_UPD_RETRY = 15           # N5b: the last update was cut off - install again
M_SELF_UPD, M_SELF_LINE, M_SEP4 = 16, 17, 18   # update NiCo itself (2026-12-27)
UNIT_RECHECK = 60.0       # seconds between "is the service there?"

# Why an update did not happen: result kind -> text key (update.ABORTS).
WHY = {"missing_link": "tray.updWhyLink", "missing_remote": "tray.updWhyRemote",
       "no_upstream": "tray.updWhyUpstream", "unreachable": "tray.updWhyUnreachable",
       "diverged": "tray.updWhyDiverged", "local": "tray.updWhyLocal",
       "unsaved": "tray.updWhyUnsaved", "busy": "tray.updWhyBusy",
       "running": "tray.updWhyRunning", "merge": "tray.updWhyMerge",
       "validator": "tray.updWhyValidator", "start": "tray.updWhyStart"}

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


def menu_items(tx: dict, st: dict | None, job_line: str | None = None,
               upd: dict | None = None, switch: str | None = None,
               offer: bool = False, poweroff: bool | None = None,
               retry: bool = False, self_upd: str | None = None,
               self_line: str | None = None) -> list[tuple[int, dict]]:
    """upd: {"line", "busy", "available"} on a machine with updates from the
    remote repository, None elsewhere. switch: "ready" offers "switch now",
    "busy" shows it greyed out, None leaves it away. offer: no updates here -
    an entry that opens NiCo, where they are switched on (Martin: one sees
    the function exists; a greyed-out entry could not be clicked).
    poweroff: while a build runs, "shut down after" with its tick; None
    leaves it away. retry: the last update was cut off (N5b).
    self_upd: "Update NiCo" - "ready", "busy" (greyed out while it runs) or
    None where NiCo is not installed with nix profile; self_line: its
    progress or last result."""
    items = [(M_STATUS, {"label": ("s", status_line(tx, st)), "enabled": ("b", False)})]
    if job_line:
        items.append((M_JOB, {"label": ("s", job_line), "enabled": ("b", False)}))
    if upd and upd.get("line"):
        items.append((M_UPD_LINE, {"label": ("s", upd["line"]), "enabled": ("b", False)}))
    items += [
        (M_SEP1, {"type": ("s", "separator")}),
        (M_OPEN, {"label": ("s", t(tx, "tray.open"))}),
        (M_QUIT_NICO, {"label": ("s", t(tx, "tray.quitNico")), "enabled": ("b", st is not None)}),
        (M_SEP2, {"type": ("s", "separator")}),
    ]
    if poweroff is not None:
        items += [(M_POWEROFF, {"label": ("s", t(tx, "poweroff.after")),
                                "toggle-type": ("s", "checkmark"),
                                "toggle-state": ("i", 1 if poweroff else 0)}),
                  (M_SEP2 + 100, {"type": ("s", "separator")})]
    if retry:
        items.append((M_UPD_RETRY, {"label": ("s", t(tx, "tray.updRetryBtn"))}))
    if switch:
        items.append((M_SWITCH_NOW, {"label": ("s", t(tx, "tray.switchNow")),
                                     "enabled": ("b", switch == "ready")}))
    if upd is not None:
        if upd.get("available"):
            items.append((M_UPD_INSTALL, {"label": ("s", t(tx, "tray.updInstall", upd["available"])),
                                          "enabled": ("b", not upd.get("busy"))}))
        items += [(M_UPD_CHECK, {"label": ("s", t(tx, "tray.updCheck")),
                                 "enabled": ("b", not upd.get("busy"))}),
                  (M_SEP3, {"type": ("s", "separator")})]
    elif offer:
        items += [(M_UPD_OFFER, {"label": ("s", t(tx, "tray.updOffer"))}),
                  (M_SEP3, {"type": ("s", "separator")})]
    if self_upd:
        if self_line:
            items.append((M_SELF_LINE, {"label": ("s", self_line), "enabled": ("b", False)}))
        items += [(M_SELF_UPD, {"label": ("s", t(tx, "header.helpUpdate")),
                                "enabled": ("b", self_upd == "ready")}),
                  (M_SEP4, {"type": ("s", "separator")})]
    return items + [(M_QUIT, {"label": ("s", t(tx, "tray.quit"))})]


def nico_blocks(port: int) -> str | None:
    """"busy" while NiCo builds or analyses, "unsaved" while a page of it
    has unsaved changes, None otherwise (also when NiCo does not answer)."""
    try:
        with urllib.request.urlopen(f"http://{HOST}:{port}/api/rebuild/status", timeout=3) as r:
            d = json.loads(r.read().decode("utf-8"))
    except (urllib.error.URLError, OSError, ValueError):
        return None
    if (d.get("job") or {}).get("running") or d.get("precheck"):
        return "busy"
    return "unsaved" if d.get("unsaved") else None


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


def set_nico_poweroff(port: int, on: bool) -> bool:
    """"Shut down after the rebuild" for NiCo's running job (N5b)."""
    token = _csrf_token(port)
    if not token:
        return False
    req = urllib.request.Request(f"http://{HOST}:{port}/api/rebuild/poweroff-after",
                                 method="POST", data=json.dumps({"on": on}).encode(),
                                 headers={"X-CSRF-Token": token,
                                          "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=5):
            return True
    except (urllib.error.URLError, OSError):
        return False


def open_nico(st: dict | None) -> bool:
    """Open NiCo in the browser; start it first when it is not running (it
    opens the browser itself then). True when NiCo was started."""
    if st:
        instance.open_running(st["port"])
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
        # Updates from the remote repository (2b). Checks and installs run in
        # a thread - fetching may wait two minutes for the network; their
        # results come back through _todo and are shown in tick().
        self.upd_known = False
        self._since_unit = UNIT_RECHECK
        self.upd_busy: str | None = None          # "check" / "install"
        self.upd_line: str | None = None
        self.upd_available = 0
        self._todo: queue.Queue = queue.Queue()
        self._upgrade_since: float | None = None  # nixos-upgrade seen running since
        self._switching = False                   # "switch now" started, not yet over
        # N5b: "shut down after" for nixos-upgrade; NiCo's own job carries
        # its own flag. No lock against shutting down - see nico/poweroff.py.
        self.poweroff_after = False
        self._nico_job: dict | None = None
        self.upd_interrupted = False
        # N5: restart into a newer installed NiCo Tray (setup.newer_installed).
        from . import setup
        self._start_store = setup.store_of(setup.stable_command())
        # Updating NiCo itself (2026-12-27): only for a NiCo from the Nix
        # store, as in the help menu; the entry is asked on the click.
        from .. import selfupdate
        self.self_store = selfupdate.running_store_path()
        self.self_busy = False
        self.self_line: str | None = None

    def refresh(self) -> None:
        from .state import ACTIVATE_UNIT, fetch_status, next_start_differs, unit_state, upgrade_state
        self.st = status()
        job, precheck, waiting = fetch_status(self.st["port"]) if self.st else (None, False, "")
        self._nico_job = job
        pending = next_start_differs()
        act = unit_state(ACTIVATE_UNIT)
        switch_running = act in ("active", "activating", "deactivating")
        self.view = self.watch.update(self.st is not None, job, upgrade_state(), precheck, waiting,
                                      pending and not switch_running)
        if switch_running:
            self.view.color, self.view.blink, self.view.line = "yellow", True, t(self.tx, "tray.switching")
        elif self._switching:
            self._switching = False
            self.view.notes.append(t(self.tx, "tray.switchDone") if act != "failed"
                                   else t(self.tx, "tray.switchFailed", "journalctl -u " + ACTIVATE_UNIT))
        title = t(self.tx, "tray.title")
        for note in self.view.notes:
            self.tray.notify(title, note)
        self._log_upgrade()
        lines = [status_line(self.tx, self.st)] + ([self.view.line] if self.view.line else [])
        if self.upd_known and self.upd_line:
            lines.append(self.upd_line)
        self.tray.set_tooltip(title, "\n".join(lines))
        upd = ({"line": self.upd_line, "busy": self.upd_busy, "available": self.upd_available}
               if self.upd_known else None)
        # "Switch now" only where the service for it exists (updates from
        # the remote repository with "boot"): elsewhere it would ask for a
        # password, and the time machine of NiCo does the same with one.
        switch = None
        if (pending or switch_running) and self._activate_known():
            switch = "busy" if switch_running else "ready"
        self_upd = ("busy" if self.self_busy else "ready") if self.self_store else None
        self.tray.set_menu(menu_items(self.tx, self.st, self.view.line, upd, switch,
                                      offer=not self.upd_known, poweroff=self._poweroff_state(),
                                      retry=self.upd_interrupted and not self.upd_busy,
                                      self_upd=self_upd, self_line=self.self_line))
        self._show_icon()

    def _activate_known(self) -> bool:
        from .state import ACTIVATE_UNIT
        from . import update as upd
        rc, out = upd._systemctl("show", "-p", "LoadState", "--value", ACTIVATE_UNIT)
        return rc == 0 and out.strip() == "loaded"

    def switch_now(self) -> None:
        from .state import ACTIVATE_UNIT
        from . import update as upd
        rc, out = upd._systemctl("start", "--no-block", "--no-ask-password", ACTIVATE_UNIT)
        if rc != 0:
            self.tray.notify(t(self.tx, "tray.title"), t(self.tx, "tray.switchFailed", out))
            return
        self._switching = True
        self._since_poll = POLL_SECONDS

    # ── updates from the remote repository (2b) ─────────────────────────────
    def _mode(self) -> str:
        """When to look, set per machine in NiCo (N5): click / ask / auto."""
        from .. import autoupgrade, validator
        from . import update as upd
        try:
            return autoupgrade.mode(upd.config_dir(), validator.running_host())
        except Exception:
            return autoupgrade.DEFAULT_MODE

    def _why(self, res) -> str:
        key = WHY.get(res.kind, "tray.updWhyStart")
        return t(self.tx, key, res.count) if res.kind == "validator" else t(self.tx, key)

    def _abort(self, res) -> None:
        """Martin: every abort is told, the line stays until the next look."""
        self.upd_available = 0
        self.upd_line = t(self.tx, "tray.updNo", self._why(res))
        self.tray.notify(t(self.tx, "tray.title"), self.upd_line)

    def start_check(self, manual: bool) -> None:
        if self.upd_busy:
            return
        from . import update as upd
        nixos_dir = upd.config_dir()
        self.upd_busy = "check"
        self.upd_line = t(self.tx, "tray.updChecking")
        def work():
            res = upd.check(nixos_dir)
            self._todo.put(lambda: self._checked(res, manual))
        threading.Thread(target=work, daemon=True).start()
        self._since_poll = POLL_SECONDS

    def _checked(self, res, manual: bool) -> None:
        self.upd_busy = None
        stamp = time.strftime("%H:%M")
        if res.kind == "none":
            # Martin: silent at login, told when asked; the line always says it.
            self.upd_available = 0
            self.upd_line = t(self.tx, "tray.updLast", stamp, t(self.tx, "tray.updLastNone"))
            if manual:
                self.tray.notify(t(self.tx, "tray.title"), t(self.tx, "tray.updNone"))
        elif res.kind == "available":
            self.upd_available = res.count
            self.upd_line = t(self.tx, "tray.updLast", stamp,
                              t(self.tx, "tray.updAvailable", res.count))
            if not manual and self._mode() == "auto":
                self.tray.notify(t(self.tx, "tray.title"), t(self.tx, "tray.updAuto", res.count))
                self.start_install()
                return
            self.tray.notify(t(self.tx, "tray.title"), t(self.tx, "tray.updAvailable", res.count),
                             actions=[("install", t(self.tx, "tray.updInstallBtn")),
                                      ("later", t(self.tx, "tray.updLaterBtn"))],
                             on_action=lambda key: key == "install" and self.start_install())
        else:
            self._abort(res)

    def start_install(self) -> None:
        if self.upd_busy:
            return
        from . import update as upd
        st = status()
        block = nico_blocks(st["port"]) if st else None
        if block:
            # NiCo builds, or something is unsaved there: tell it, keep the
            # offer - "install" in the menu tries again.
            available = self.upd_available
            self._abort(upd.Result(block))
            self.upd_available = available
            return
        nixos_dir = upd.config_dir()
        self.upd_busy = "install"
        self.upd_line = t(self.tx, "tray.updInstalling")
        def work():
            res = upd.install(nixos_dir)
            self._todo.put(lambda: self._installed(res))
        threading.Thread(target=work, daemon=True).start()
        self._since_poll = POLL_SECONDS

    def _installed(self, res) -> None:
        self.upd_busy = None
        if res.kind == "started":
            from . import update as upd
            upd.mark_started()
            self.upd_interrupted = False
            self.upd_available = 0
            self.upd_line = None             # the run itself shows from now on
        else:
            self._abort(res)

    def _log_upgrade(self) -> None:
        """A finished nixos-upgrade gets its log in the archive, as a rebuild
        does: what the service wrote to the journal while it ran."""
        from .state import upgrade_state
        state = upgrade_state()
        running = state in ("active", "activating", "reloading", "deactivating")
        if running and self._upgrade_since is None:
            self._upgrade_since = time.time() - 5
            # Martin 2026-12-21: short, with the one thing to do.
            self.tray.notify(t(self.tx, "tray.title"), t(self.tx, "tray.updRunning"),
                             actions=[("poweroff", t(self.tx, "tray.poweroffAfterBtn"))],
                             on_action=self._poweroff_after_clicked)
        elif not running and self._upgrade_since is not None:
            since, self._upgrade_since = self._upgrade_since, None
            from . import update as upd
            upd.clear_mark()
            if self.poweroff_after:
                self.poweroff_after = False
                self._poweroff(state != "failed")
            from .. import atomic, rebuildlog, validator
            from . import update as upd
            try:
                rebuildlog.log_dir().mkdir(parents=True, exist_ok=True)
                atomic.write_text(rebuildlog.new_path("upgrade", validator.running_host(),
                                                      state != "failed"),
                                  upd.journal_since(since) + "\n")
                rebuildlog.prune()
            except OSError:
                pass

    # ── updating NiCo itself (Martin, 2026-12-25, after 0.34.0) ────────────
    def self_update(self) -> None:
        """Running NiCo: hand it over - it opens with the question of its
        help menu, and the update runs in its monitor, never beside a
        rebuild. Not running: the tray runs the same command itself and
        tells the result by notification; it restarts into the new version
        by itself (_restart_if_updated)."""
        if self.self_busy:
            return
        title = t(self.tx, "tray.title")
        st = status()
        if st and st.get("ui") == "terminal":
            self.tray.notify(title, t(self.tx, "tray.selfUpdTerminal"))
            return
        if st:
            instance.open_running_page(st["port"], "?do=selfupdate")
            return
        from .. import hostread
        if hostread.allowed(hostread.PROFILE):
            self._start_self_update()
            return
        # The release to read the installed programs, as the web asks it.
        def answer(key: str) -> None:
            if key == "always":
                config_manager.save_app_settings({hostread.PROFILE: True})
            if key in ("always", "once"):
                self._start_self_update()
        self.tray.notify(t(self.tx, "header.helpUpdate"), t(self.tx, "hostRead.askProfile"),
                         actions=[("once", t(self.tx, "hostRead.once")),
                                  ("always", t(self.tx, "hostRead.release"))],
                         on_action=answer)

    def _start_self_update(self) -> None:
        if self.self_busy:
            return
        from .. import selfupdate
        self.self_busy = True
        self.self_line = t(self.tx, "tray.selfUpdRunning")
        self.tray.notify(t(self.tx, "tray.title"), self.self_line)
        store = self.self_store
        def work():
            try:
                res = selfupdate.run_upgrade(store)
            except Exception as exc:          # never leave the entry greyed out
                res = {"ok": False, "output": str(exc), "error": ""}
            self._todo.put(lambda: self._self_updated(res))
        threading.Thread(target=work, daemon=True).start()
        self._since_poll = POLL_SECONDS

    def _self_updated(self, res: dict) -> None:
        self.self_busy = False
        log = self._log_self_update(res)
        if res.get("error"):
            key = "errors." + res["error"]
            msg = t(self.tx, "tray.selfUpdFailed", t(self.tx, key) if key in self.tx else res["error"])
        elif not res.get("ok"):
            msg = t(self.tx, "tray.selfUpdFailed", log or "")
        elif res.get("same"):
            msg = t(self.tx, "selfupdate.upToDate", res.get("new_version", ""))
        else:
            msg = t(self.tx, "tray.selfUpdDone", res.get("old_version", "?"), res.get("new_version", "?"))
        self.self_line = msg
        self.tray.notify(t(self.tx, "tray.title"), msg)
        self._since_unit = UNIT_RECHECK          # look for the new tray soon
        self._since_poll = POLL_SECONDS

    def _log_self_update(self, res: dict) -> str:
        """The output into the archive of run logs, as a rebuild's."""
        if not res.get("output"):
            return ""
        from .. import atomic, rebuildlog
        try:
            rebuildlog.log_dir().mkdir(parents=True, exist_ok=True)
            path = rebuildlog.new_path("selfupdate", "", bool(res.get("ok")))
            atomic.write_text(path, res["output"] + "\n")
            rebuildlog.prune()
            return str(path)
        except OSError:
            return ""

    # ── shutting down during a build (N5b) ──────────────────────────────────
    def _poweroff_state(self) -> bool | None:
        """The tick of "shut down after", None while nothing builds."""
        if self._upgrade_since is not None:
            return self.poweroff_after
        job = self._nico_job or {}
        if job.get("running") and job.get("can_poweroff"):
            return bool(job.get("poweroff_after"))
        return None

    def _poweroff_after_clicked(self, key: str) -> None:
        if key == "poweroff" and self._upgrade_since is not None:
            self.poweroff_after = True
            self._since_poll = POLL_SECONDS          # the tick shows soon

    def toggle_poweroff(self) -> None:
        if self._upgrade_since is not None:
            self.poweroff_after = not self.poweroff_after
        else:
            job = self._nico_job or {}
            st = status()
            if st and job.get("running"):
                set_nico_poweroff(st["port"], not job.get("poweroff_after"))
        self._since_poll = POLL_SECONDS

    def _poweroff(self, ok: bool) -> None:
        """The end of an update with "shut down after": through the desktop,
        never after a failure."""
        from .. import poweroff
        title = t(self.tx, "tray.title")
        if not ok:
            self.tray.notify(title, t(self.tx, "poweroff.failedBuild"))
            return
        if poweroff.power_off():
            self.tray.notify(title, t(self.tx, "poweroff.unknownDesktop", poweroff.desktop() or "?"))
        else:
            self.tray.notify(title, t(self.tx, "poweroff.started"))

    def check_interrupted(self) -> None:
        """At start: an update this tray began was cut off (shut down while
        it built) - say so and offer it again (N5b)."""
        from . import update as upd
        try:
            cut = upd.interrupted()
        except Exception:
            cut = False
        if not cut:
            return
        self.upd_interrupted = True
        self.tray.notify(t(self.tx, "tray.title"), t(self.tx, "tray.updInterrupted"),
                         actions=[("retry", t(self.tx, "tray.updRetryBtn")),
                                  ("later", t(self.tx, "tray.updLaterBtn"))],
                         on_action=lambda key: key == "retry" and self.start_install())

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
        while True:                              # results of the update thread
            try:
                self._todo.get_nowait()()
            except queue.Empty:
                break
        self._since_unit += 0.7
        if self._since_unit >= UNIT_RECHECK:
            self._since_unit = 0.0
            from . import update as upd
            known = upd.unit_known()
            if known and not self.upd_known:
                self.upd_known = True
                if self._mode() != "click":
                    self.start_check(manual=False)   # at start, and once switched on
            self.upd_known = known
            self._restart_if_updated()
        self._since_poll += 0.7
        self._blink_on = not self._blink_on
        if self._since_poll >= POLL_SECONDS:
            self._since_poll = 0.0
            self.refresh()
        elif self.view and self.view.blink:
            self._show_icon()

    def _restart_if_updated(self) -> None:
        """After "Update NiCo" the installed command leads to the new version:
        go on as that one (Martin: after the update, NiCo Tray restarts). Not
        while it installs or checks - that work would be cut off."""
        from . import setup
        new = setup.newer_installed(self._start_store)
        if not new or self.upd_busy or self._switching:
            return
        setup.withdraw()
        try:
            os.execv(new, [new])
        except OSError:
            self._start_store = None             # do not try every minute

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
        elif item == M_UPD_OFFER:
            self.show()
        elif item == M_SWITCH_NOW:
            self.switch_now()
        elif item == M_UPD_CHECK:
            self.start_check(manual=True)
        elif item in (M_UPD_INSTALL, M_UPD_RETRY):
            self.start_install()
        elif item == M_POWEROFF:
            self.toggle_poweroff()
        elif item == M_SELF_UPD:
            self.self_update()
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
        from . import setup
        setup.announce()                         # NiCo can end this tray (N5)
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
        try:
            self.check_interrupted()
            self.refresh()
            self.tray.run(self.tick, 0.7)
        finally:
            setup.withdraw()
        return 0


def main() -> int:
    try:
        return TrayApp().run()
    except KeyboardInterrupt:
        return 0
