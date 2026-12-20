#!/usr/bin/env python3
"""Beenden wartet auf Schreibvorgänge (Revision 2026-12-19, Befund 07).

/api/shutdown beendete den Prozess sofort (os._exit nach 0,3 s) – auch mitten
in einem Import zwischen Löschen und Schreiben. Jetzt läuft es wie der
Neustart durch den Schreibschutz (writeguard): abgelehnt, solange eine
Aktion die Config allein hält; wartet auf laufende Schreibvorgänge; hält die
Config bis zum Ende. Das Prozessende wird im Test abgefangen.

Lauf: nix-shell shell.nix --run "python testing/routes/test_shutdown_guard.py"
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
(cfg / "configuration.nix").write_text("{ ... }:\n{\n}\n", encoding="utf-8")

from nico import server, writeguard  # noqa: E402

FAILS = []
def check(name, cond, detail=""):
    print(("  OK   " if cond else "  FAIL ") + name + ("" if cond else f"  [{detail}]"))
    if not cond:
        FAILS.append(name)

exits = []
real_exit = os._exit
os._exit = lambda code=0: exits.append(code)

app = server.create_app()
client = app.test_client()
page = client.get("/").get_data(as_text=True)
m = re.search(r'<meta name="csrf-token" content="([^"]+)"', page)
H = {"X-CSRF-Token": m.group(1) if m else ""}

try:
    print("1. Ein Import hält die Config: Beenden abgelehnt")
    check("Import hält die Config", writeguard.enter_exclusive("import") is None)
    r = client.post("/api/shutdown", headers=H)
    check("409", r.status_code == 409, r.status_code)
    check("Grund ERR_BUSY_CONFIG_ACTION",
          (r.get_json() or {}).get("error") == "ERR_BUSY_CONFIG_ACTION", r.get_json())
    time.sleep(0.5)
    check("Prozess läuft weiter", exits == [], exits)
    writeguard.leave_exclusive()

    print("\n2. Ein Speichern läuft: Beenden wartet darauf")
    check("Speichern läuft", writeguard.enter_shared() is None)
    done = {}
    t = threading.Thread(target=lambda: done.update(r=client.post("/api/shutdown", headers=H)))
    t.start()
    time.sleep(0.6)
    check("Beenden wartet noch", "r" not in done and exits == [], (done, exits))
    writeguard.leave_shared()
    t.join(6)
    check("danach beendet", done.get("r") is not None and done["r"].status_code == 200,
          done.get("r") and done["r"].status_code)
    time.sleep(0.6)
    check("Prozessende ausgelöst", exits == [0], exits)
    check("Config bleibt bis zum Ende gehalten", writeguard.state()["exclusive"] == "shutdown",
          writeguard.state())
    r = client.post("/api/file", headers=H, json={"files": [
        {"path": "configuration.nix", "content": "{ }\n"}]})
    check("neues Speichern danach abgelehnt", r.status_code == 409, r.status_code)
    check("… mit ERR_BUSY_SHUTDOWN", (r.get_json() or {}).get("error") == "ERR_BUSY_SHUTDOWN",
          r.get_json())
    writeguard.leave_exclusive()

    print("\n3. Ein Speichern hängt: Beenden gibt auf, nichts gehalten")
    writeguard.WAIT_SECONDS = 0.5
    exits.clear()
    writeguard.enter_shared()
    r = client.post("/api/shutdown", headers=H)
    check("409 ERR_BUSY_WRITE", r.status_code == 409
          and (r.get_json() or {}).get("error") == "ERR_BUSY_WRITE", (r.status_code, r.get_json()))
    time.sleep(0.5)
    check("Prozess läuft weiter", exits == [], exits)
    check("Config danach frei", writeguard.state()["exclusive"] is None, writeguard.state())
    writeguard.leave_shared()

    print("\n4. Ein Rebuild läuft: Beenden abgelehnt (VM-Test 2026-12-20)")
    from nico.routes import rebuild as rb
    # Group 2 quit for real: in the app the process ends there, holding the
    # reservation. Give it back to go on.
    check("Beenden aus 2 hält die Reservierung", rb.busy_code() == "ERR_BUSY_SHUTDOWN", rb.busy_code())
    rb.release()
    exits.clear()
    with rb._job_cv:
        rb._job = {"mode": "switch", "running": True}
    r = client.get("/api/shutdown/check")
    check("Vorabfrage meldet den Rebuild",
          (r.get_json() or {}).get("busy") == "ERR_REBUILD_RUNNING", r.get_json())
    r = client.post("/api/shutdown", headers=H)
    check("409 ERR_REBUILD_RUNNING", r.status_code == 409
          and (r.get_json() or {}).get("error") == "ERR_REBUILD_RUNNING",
          (r.status_code, r.get_json()))
    time.sleep(0.5)
    check("Prozess läuft weiter", exits == [], exits)
    check("Config danach frei", writeguard.state()["exclusive"] is None, writeguard.state())
    with rb._job_cv:
        rb._job["mode"] = "dryrun"
    check("Dry-Run ebenso", (client.get("/api/shutdown/check").get_json() or {}).get("busy")
          == "ERR_BUSY_DRYRUN")
    with rb._job_cv:
        rb._job = None
    check("ohne Job: Vorabfrage frei",
          (client.get("/api/shutdown/check").get_json() or {}).get("busy") is None)

    print("\n5. Vorabfrage hält und stoppt nichts")
    check("Reservierung frei nach der Vorabfrage", rb.reserve("rebuild") is None)
    check("… und belegt sie jetzt", rb.busy_code() == "ERR_REBUILD_RUNNING", rb.busy_code())
    rb.release()
    check("wieder frei", rb.busy_code() is None, rb.busy_code())

    print("\n6. Beenden aus NiCo Tray bei Ungespeichertem (Martin 2026-12-20)")
    exits.clear()
    TA = dict(H, **{"X-NiCo-Tab": "tab-a", "Content-Type": "application/json"})
    r = client.post("/api/page/state", headers=TA, data=json.dumps({"dirty": True}))
    check("Seite meldet Ungespeichertes", r.status_code == 200 and server.unsaved_pages() == 1,
          (r.status_code, server.unsaved_pages()))
    r = client.post("/api/shutdown?from=tray", headers=H)
    check("aus NiCo Tray abgelehnt: ERR_TRAY_UNSAVED", r.status_code == 409
          and (r.get_json() or {}).get("error") == "ERR_TRAY_UNSAVED", (r.status_code, r.get_json()))
    time.sleep(0.5)
    check("Prozess läuft weiter", exits == [], exits)
    check("Reservierung nicht genommen", rb.busy_code() is None, rb.busy_code())
    client.post("/api/page/state", headers=TA, data=json.dumps({"dirty": False}))
    check("gespeichert: nichts Ungespeichertes mehr", server.unsaved_pages() == 0)
    client.post("/api/page/state", headers=TA, data=json.dumps({"dirty": True}))
    with server._pages_lock:
        server._pages["tab-a"] = (True, server._pages["tab-a"][1] - server.PAGE_STALE - 1, "")
    check("stumme Seite zählt nach einer Minute nicht mehr", server.unsaved_pages() == 0)
    client.post("/api/page/state", headers=TA, data=json.dumps({"dirty": True}))
    client.post("/api/page/state", headers=TA, data=json.dumps({"closed": True}))
    check("geschlossene Seite ist weg", "tab-a" not in server._pages)
    client.post("/api/page/state", headers=TA, data=json.dumps({"dirty": False, "waiting": "sudo"}))
    check("Seite wartet auf das Passwort", server.waiting_for_user() == "sudo", server.waiting_for_user())
    check("… im Status für NiCo Tray",
          client.get("/api/rebuild/status").get_json().get("waiting") == "sudo")
    client.post("/api/page/state", headers=TA, data=json.dumps({"dirty": False, "waiting": "rm -rf"}))
    check("fremder Wert wird nicht übernommen", server.waiting_for_user() == "")
    client.post("/api/page/state", headers=TA, data=json.dumps({"dirty": False, "waiting": "question"}))
    with server._pages_lock:
        d0, s0, w0 = server._pages["tab-a"]
        server._pages["tab-a"] = (d0, s0 - server.PAGE_STALE - 1, w0)
    check("stumme Seite wartet nach einer Minute nicht mehr", server.waiting_for_user() == "")
    client.post("/api/page/state", headers=TA, data=json.dumps({"closed": True}))
    r = client.post("/api/page/state", headers={"Content-Type": "application/json"},
                    data=json.dumps({"dirty": True}))
    check("ohne Token abgelehnt", r.status_code == 403, r.status_code)
    from nico import writeguard as wg
    check("schreibt nichts an der Config (writeguard)", wg.classify("/api/page/state", "POST", True) is None)

    print("\n7. Beenden sagt es den offenen Seiten zuerst (Beendet ≠ Absturz)")
    exits.clear()
    with server._pages_lock:
        server._pages.clear()
    server._quit_at = None
    r = client.post("/api/page/state", headers=TA, data=json.dumps({"dirty": False}))
    check("ohne Beenden: quitting false", (r.get_json() or {}).get("quitting") is False, r.get_json())
    server._quit_at = time.monotonic() + 0.01
    th = threading.Thread(target=server._quit_after_pages, daemon=True); th.start()
    time.sleep(0.8)
    check("wartet, bis die Seite es abgeholt hat", exits == [], exits)
    r = client.post("/api/page/state", headers=TA, data=json.dumps({"dirty": False}))
    check("Seite bekommt quitting true", (r.get_json() or {}).get("quitting") is True, r.get_json())
    th.join(2); time.sleep(0.5)
    check("danach endet NiCo", exits == [0], exits)
    exits.clear()
    real_wait = server.QUIT_WAIT
    server.QUIT_WAIT = 1.0
    server._quit_at = time.monotonic() + 0.01
    t0 = time.time()
    th = threading.Thread(target=server._quit_after_pages, daemon=True); th.start()
    th.join(3); time.sleep(0.5)
    check("eine Seite, die sich nicht meldet, hält das Ende nicht auf",
          exits == [0] and time.time() - t0 < 2.5, (exits, round(time.time() - t0, 1)))
    server.QUIT_WAIT = real_wait
    server._quit_at = None
    with server._pages_lock:
        server._pages.clear()
finally:
    os._exit = real_exit

print()
if FAILS:
    print(f"{len(FAILS)} FEHLER")
    sys.exit(1)
print("Alle Prüfungen bestanden.")
