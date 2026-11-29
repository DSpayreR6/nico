#!/usr/bin/env python3
"""Vorab-Analyse abbrechen (Martin, 2026-11-29).

Anlass: Rebuild geklickt, Vorab-Analyse lief, „Überspringen“ geklickt – und
der Rebuild wurde mit „läuft bereits“ abgewiesen. „Überspringen“ schloss nur
das Fenster; der Dry-Build (mit Flake-Update minutenlang) lief unsichtbar
weiter und hielt die Sperre, unter dem Namen „rebuild“.

Geprüft wird:
  1. prebuild: ein laufender Dry-Build lässt sich abbrechen, samt Kindern;
     ein Abbruch vor dem Start verhindert den Start.
  2. Sperre: die Analyse hält sie unter eigenem Namen; jede andere Aktion
     (Rebuild, Dry-Run, Mehrdatei-Aktion) bricht sie ab und übernimmt,
     eine zweite Analyse wird mit ERR_BUSY_PRECHECK abgewiesen.
  3. Route /api/rebuild/precheck/cancel: CSRF, ohne Analyse folgenlos,
     mit Analyse bricht sie die Route-Antwort mit cancelled ab.

Lauf: nix-shell shell.nix --run "python testing/routes/test_precheck_cancel.py"
"""
import json
import os
import re
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

xdg = Path(tempfile.mkdtemp(prefix="nico-xdg-"))
os.environ["XDG_CONFIG_HOME"] = str(xdg)
cfg = Path(tempfile.mkdtemp(prefix="nico-cfg-"))
(xdg / "nico").mkdir(parents=True)
(xdg / "nico" / "settings.json").write_text(
    json.dumps({"nixos_config_dir": str(cfg), "language": "de", "git_sync": False}),
    encoding="utf-8")
(cfg / "config.json").write_text(json.dumps({"hosts_dir": "hosts"}), encoding="utf-8")
(cfg / "configuration.nix").write_text("{ ... }: { }\n", encoding="utf-8")

from nico import prebuild, server  # noqa: E402
from nico.routes import rebuild as rb  # noqa: E402

fails = []


def check(label, cond, got=None):
    print(("  OK   " if cond else "  FAIL ") + label
          + ("" if cond or got is None else f"  (war: {got})"))
    if not cond:
        fails.append(label)


# A dry build that takes long and has a child, like nixos-rebuild → nix.
pidfile = cfg / "child.pid"
SLOW = ["sh", "-c", f"sleep 60 & echo $! > {pidfile}; wait"]
orig_cmd = prebuild.dry_build_cmd
prebuild.dry_build_cmd = lambda *a, **k: SLOW


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False


def run_in_thread(fn):
    box = {}
    t = threading.Thread(target=lambda: box.setdefault("r", fn()), daemon=True)
    t.start()
    return t, box


def wait_for(cond, secs=5.0):
    end = time.time() + secs
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


# ── 1. prebuild ──────────────────────────────────────────────────────────────
print("\n1. prebuild")
pidfile.unlink(missing_ok=True)
prebuild.arm()
t, box = run_in_thread(lambda: prebuild.precheck(str(cfg), False))
check("Dry-Build gestartet", wait_for(lambda: pidfile.exists() and pidfile.read_text().strip()))
child = int(pidfile.read_text().strip())
t0 = time.time()
check("cancel meldet laufenden Prozess", prebuild.cancel() is True)
t.join(10)
check("precheck kehrt sofort zurück", not t.is_alive() and time.time() - t0 < 5, time.time() - t0)
check("Ergebnis: nicht ok, cancelled", box.get("r", {}).get("ok") is False
      and box.get("r", {}).get("cancelled") is True, box.get("r"))
check("Kindprozess (nix) mit beendet", wait_for(lambda: not alive(child)), child)

pidfile.unlink(missing_ok=True)
prebuild.arm()
prebuild.cancel()
r = prebuild.precheck(str(cfg), False)
check("Abbruch vor dem Start: kein Prozess", not pidfile.exists())
check("… Ergebnis cancelled", r.get("cancelled") is True, r)

prebuild.arm()
check("cancel ohne laufende Analyse: False", prebuild.cancel() is False)

# ── 2. Sperre ────────────────────────────────────────────────────────────────
print("\n2. Sperre")


def hold_precheck():
    """Like the route: reserve, run the forecast, release."""
    busy = rb.reserve("precheck")
    if busy:
        return {"busy": busy}
    try:
        return prebuild.precheck(str(cfg), False)
    finally:
        rb.release()


for kind in ("rebuild", "dryrun", "move"):
    pidfile.unlink(missing_ok=True)
    t, box = run_in_thread(hold_precheck)
    wait_for(pidfile.exists)
    check(f"Analyse hält die Sperre unter eigenem Namen ({kind})", rb._holder == "precheck", rb._holder)
    if kind == "rebuild":
        check("zweite Analyse: ERR_BUSY_PRECHECK", rb.reserve("precheck") == "ERR_BUSY_PRECHECK")
    t0 = time.time()
    got = rb.reserve(kind)
    check(f"{kind} bricht die Analyse ab und übernimmt", got is None, got)
    check(f"… ohne lange Wartezeit", time.time() - t0 < 8, time.time() - t0)
    t.join(10)
    check(f"… Analyse endete mit cancelled", box.get("r", {}).get("cancelled") is True, box.get("r"))
    if got is None:
        check(f"… Sperre gehört jetzt {kind}", rb._holder == kind, rb._holder)
        rb.release()

pidfile.unlink(missing_ok=True)
t, box = run_in_thread(hold_precheck)
wait_for(pidfile.exists)
got = rb.reserve_config_action("import")
check("Mehrdatei-Aktion bricht die Analyse ab", got is None, got)
t.join(10)
if got is None:
    rb.release_config_action()
check("Danach ist alles frei", rb.reserve("rebuild") is None)
rb.release()

# ── 3. Route ─────────────────────────────────────────────────────────────────
print("\n3. Route /api/rebuild/precheck/cancel")
app = server.create_app()
client = app.test_client()
page = client.get("/").get_data(as_text=True)
csrf = re.search(r'<meta name="csrf-token" content="([^"]+)"', page).group(1)
H = {"X-CSRF-Token": csrf, "Content-Type": "application/json"}

r = client.post("/api/rebuild/precheck/cancel")
check("ohne CSRF abgelehnt", r.status_code == 403, r.status_code)
r = client.post("/api/rebuild/precheck/cancel", headers=H)
check("ohne Analyse: cancelled false", (r.get_json() or {}).get("cancelled") is False, r.get_json())

pidfile.unlink(missing_ok=True)
t, box = run_in_thread(lambda: client.post("/api/rebuild/precheck", headers=H,
                                           data=json.dumps({})).get_json())
check("Analyse über die Route gestartet", wait_for(pidfile.exists))
r = client.post("/api/rebuild/precheck/cancel", headers=H)
check("Abbruch bestätigt", (r.get_json() or {}).get("cancelled") is True, r.get_json())
t.join(10)
check("Analyse-Antwort: cancelled", (box.get("r") or {}).get("cancelled") is True, box.get("r"))
check("Sperre wieder frei", rb.reserve("rebuild") is None)
rb.release()

prebuild.dry_build_cmd = orig_cmd

print()
if fails:
    print("FEHLGESCHLAGEN:", len(fails))
    for x in fails:
        print("  -", x)
    sys.exit(1)
print("Alle Prüfungen bestanden.")
