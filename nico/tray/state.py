"""What NiCo Tray shows while something builds (N2, Martin 2026-12-20).

Pure logic, testable without a session bus: Watch.update() takes what was
read (NiCo's job from /api/rebuild/status, the state of nixos-upgrade) and
returns the icon, the status line and the notifications to send.

- A running job of NiCo or a running nixos-upgrade (system.autoUpgrade):
  the N blinks yellow, the status line names the run and its phase.
- At the end a notification. A failed run leaves the N red until it was seen
  in NiCo (the monitor closed: the job's "acked") or a later run succeeds;
  the dry run never turns it red, it only reports.
- nixos-upgrade is watched without NiCo: red after a failure the tray saw
  happen, until the unit leaves "failed" or a run of NiCo succeeds.
- Steady yellow while the next start would bring another system (b2).
"""
from __future__ import annotations

import json
import os
import subprocess
import urllib.error
import urllib.request
from dataclasses import dataclass, field

UPGRADE_UNIT = "nixos-upgrade.service"
ACTIVATE_UNIT = "nico-activate.service"    # "switch now" (generator.auto_upgrade_lines)
CURRENT_SYSTEM = "/run/current-system"
NEXT_SYSTEM = "/nix/var/nix/profiles/system"
_RUNNING = {"active", "activating", "reloading", "deactivating"}

# Phase names as the monitor of NiCo shows them (index.html, rph-*): kept in
# English there too.
PHASES = {"analysing": "Analysing", "evaluating": "Evaluating", "fetching": "Fetching",
          "building": "Building", "activating": "Activating"}


def fetch_status(port: int) -> tuple[dict | None, bool, str]:
    """NiCo's current or last job (None without one or without an answer),
    whether the forecast before a rebuild runs, and what a page waits for
    from the user ("sudo", "question" or "")."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/rebuild/status", timeout=3) as r:
            d = json.loads(r.read().decode("utf-8"))
    except (urllib.error.URLError, OSError, ValueError):
        return None, False, ""
    w = d.get("waiting")
    return d.get("job"), bool(d.get("precheck")), w if w in ("sudo", "question") else ""


def upgrade_state() -> str:
    """systemctl is-active for nixos-upgrade: active, inactive, failed …;
    "" when systemd cannot be asked."""
    try:
        res = subprocess.run(["systemctl", "is-active", UPGRADE_UNIT],
                             capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return ""
    return res.stdout.strip()


def unit_state(unit: str) -> str:
    try:
        res = subprocess.run(["systemctl", "is-active", unit],
                             capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return ""
    return res.stdout.strip()


def next_start_differs() -> bool:
    """The system of the next start is not the running one: after an update
    or a rebuild with "boot", after "from the next start" in the time
    machine, after "test". b2, Martin 2026-12-20: the N stays yellow then,
    and "switch now" activates what the next start would bring."""
    try:
        cur = os.path.realpath(CURRENT_SYSTEM)
        nxt = os.path.realpath(NEXT_SYSTEM)
    except OSError:
        return False
    return os.path.isdir(cur) and os.path.isdir(nxt) and cur != nxt


def job_label_key(mode: str) -> tuple[str, list]:
    """The text key (and its argument) naming a job of NiCo."""
    if mode == "dryrun":
        return "dryrun.title", []
    if mode == "selfupdate":
        return "header.helpUpdate", []
    if mode.startswith("generation"):
        return "tray.jobGeneration", []
    return "tray.jobRebuild", [mode]


@dataclass
class View:
    color: str                      # grey, green, yellow, red
    blink: bool = False             # in turn with blink_color
    line: str | None = None         # status line while running / after a failure
    notes: list = field(default_factory=list)
    blink_color: str = "white"      # "white" = the icon unchanged


class Watch:
    def __init__(self, t):
        """t(key, *args) -> text in NiCo's language."""
        self.t = t
        self.seen_running: str | None = None   # id of the job last seen running
        self.upgrade_was_running = False
        self.upgrade_failed = False

    def _label(self, mode: str) -> str:
        key, args = job_label_key(mode)
        return self.t(key, *args)

    def update(self, nico_runs: bool, job: dict | None, upgrade: str,
               precheck: bool = False, waiting: str = "", pending: bool = False) -> View:
        notes: list = []

        # NiCo's job
        job_running = bool(job and job.get("running"))
        if job_running:
            self.seen_running = job["id"]
        elif job and self.seen_running == job.get("id"):
            self.seen_running = None
            label = self._label(job.get("mode", ""))
            if job.get("mode") == "dryrun":
                notes.append(self.t("dryrun.success" if job.get("success") else "dryrun.failed"))
                notes[-1] = f"{label}: {notes[-1]}"
            elif job.get("success"):
                notes.append(self.t("tray.done", label))
            else:
                notes.append(self.t("tray.failed", label))
        if job and not job.get("running") and job.get("success") and job.get("mode") != "dryrun":
            self.upgrade_failed = False

        # nixos-upgrade
        up_running = upgrade in _RUNNING
        if self.upgrade_was_running and not up_running:
            label = self.t("tray.jobUpgrade")
            if upgrade == "failed":
                self.upgrade_failed = True
                notes.append(self.t("tray.failed", label))
            else:
                notes.append(self.t("tray.done", label))
        if upgrade and upgrade != "failed" and not up_running:
            self.upgrade_failed = False      # reset or a later run succeeded
        self.upgrade_was_running = up_running

        if waiting:
            # The user has to act (Martin 2026-12-20): yellow and red in
            # turn - plain red means "failed", plain yellow blinking "works".
            what = self.t("tray.waitSudo" if waiting == "sudo" else "tray.waitQuestion")
            return View("yellow", True, self.t("tray.waiting", what), notes, blink_color="red")
        if job_running:
            phase = PHASES.get(job.get("phase") or "")
            label = self._label(job.get("mode", ""))
            line = self.t("tray.runningPhase", label, phase) if phase else self.t("tray.running", label)
            return View("yellow", True, line, notes)
        if precheck:
            # The forecast before a rebuild: its first phase, as in the
            # monitor. No notification of its own - the rebuild brings one.
            return View("yellow", True,
                        self.t("tray.runningPhase", self.t("rebuild.title"), PHASES["analysing"]), notes)
        if up_running:
            return View("yellow", True, self.t("tray.running", self.t("tray.jobUpgrade")), notes)
        job_red = bool(job and not job.get("running") and job.get("success") is False
                       and job.get("mode") != "dryrun" and not job.get("acked"))
        if job_red:
            return View("red", False, self.t("tray.failed", self._label(job.get("mode", ""))), notes)
        if self.upgrade_failed:
            return View("red", False, self.t("tray.failed", self.t("tray.jobUpgrade")), notes)
        if pending:
            # Steady yellow: blinking means "works", yellow/red "waits for
            # you", red "failed" - this one only says "not active yet".
            return View("yellow", False, self.t("tray.pending"), notes)
        return View("green" if nico_runs else "grey", False, None, notes)
