#!/usr/bin/env python3
"""NiCo Tray, Gerüst N1 (manifest 0.31.0, Punkt 3).

  1. Anmeldedatei (nico/instance.py): schreiben, lesen, fremde PID bleibt
     liegen, toter Prozess gilt als „läuft nicht“, Beenden und Neustart
     (server._exit_soon) räumen sie weg.
  2. Icon: das NiCo-Icon, nur das N wechselt die Farbe (Martin 2026-12-20),
     Zahnrad-Stücke und Hintergrund bleiben; „white“ ist das Original.
  3. Texte und Menü: alle tray.*-Schlüssel in allen sieben Sprachen, Menü
     mit Statuszeile; „NiCo beenden“ nur, wenn NiCo läuft.
  4. Über D-Bus, auf einem eigenen Bus (dbus-run-session) mit nachgebautem
     Tray-Wächter: NiCo Tray meldet sich an, zeigt grau, wird grün, sobald NiCo
     sich anmeldet (Farbe des N); startet der Wächter erst nach NiCo Tray
     (Anmeldung) oder neu, meldet es sich (wieder) an; „NiCo beenden“ bei laufendem Rebuild bringt den Grund als
     Benachrichtigung; ein zweites NiCo Tray startet nicht; „NiCo Tray beenden“ endet.
     N2: Rebuild läuft → N blinkt gelb, Zeile mit Phase; Ende fehlgeschlagen
     → Benachrichtigung, rot bis „gesehen“; nixos-upgrade per nachgebautem
     systemctl.
  2b. N2 ohne Bus: Phase im Status von NiCo (rebuild._job_append), Ablauf
     der Anzeige (tray/state.py, Watch) für Rebuild, Dry-Run, nixos-upgrade.

Lauf: nix-shell shell.nix --run "python testing/routes/test_tray.py"
"""
import http.server
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

FAILS = []
def check(name, cond, detail=""):
    print(("  OK   " if cond else "  FAIL ") + name + ("" if cond else f"  [{detail}]"))
    if not cond:
        FAILS.append(name)

def done():
    print()
    if FAILS:
        print(f"{len(FAILS)} FEHLER")
        sys.exit(1)
    print("Alle Prüfungen bestanden.")
    sys.exit(0)


# ── Part 4 runs inside its own session bus ──────────────────────────────────
if os.environ.get("TRAY_TEST_BUS") == "1":
    from jeepney import DBusAddress, HeaderFields, MessageType, MatchRule, new_method_call, new_method_return
    from jeepney.bus_messages import message_bus
    from jeepney.io.blocking import open_dbus_connection

    runtime = Path(os.environ["XDG_RUNTIME_DIR"])

    # A fake NiCo: the page with a token, /api/rebuild/status from JOB, and
    # /api/shutdown refusing like during a rebuild.
    JOB = {"job": None}
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/api/rebuild/status":
                body = json.dumps(JOB).encode()
            else:
                body = b'<meta name="csrf-token" content="tok">'
            self.send_response(200); self.send_header("Content-Length", str(len(body)))
            self.end_headers(); self.wfile.write(body)
        def do_POST(self):
            ok_token = self.headers.get("X-CSRF-Token") == "tok"
            body = json.dumps({"error": "ERR_REBUILD_RUNNING" if ok_token else "ERR_CSRF"}).encode()
            self.send_response(409); self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
        def log_message(self, *a): pass
    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    conn = open_dbus_connection(bus="SESSION")
    conn.send_and_get_reply(message_bus.RequestName("org.freedesktop.Notifications"))
    conn.send_and_get_reply(message_bus.AddMatch(MatchRule(type="signal")))
    # A fake systemctl: nixos-upgrade's state from a file.
    fakebin = runtime / "fakebin"; fakebin.mkdir()
    up_file = runtime / "upgrade-state"; up_file.write_text("inactive")
    (fakebin / "systemctl").write_text(f"#!/bin/sh\ncat {up_file}\n")
    (fakebin / "systemctl").chmod(0o755)
    env = dict(os.environ, PATH=f"{fakebin}:{os.environ['PATH']}")
    trayp = subprocess.Popen([sys.executable, "-m", "nico.tray"], cwd=ROOT, env=env)
    # Laptop test 2026-12-21: at login NiCo Tray started before the panel and
    # quit with "no tray". The watcher comes only now, after the start.
    time.sleep(3)
    early_alive = trayp.poll() is None
    conn.send_and_get_reply(message_bus.RequestName("org.kde.StatusNotifierWatcher"))

    state = {"bus": None, "notes": [], "heads": [], "sig": {}}
    def pump(seconds, until=None):
        end = time.time() + seconds
        while time.time() < end:
            if until and until():
                return True
            try:
                msg = conn.receive(timeout=0.2)
            except TimeoutError:
                continue
            h = msg.header; m = h.fields.get(HeaderFields.member)
            if h.message_type == MessageType.method_call and m == "RegisterStatusNotifierItem":
                state["bus"] = msg.body[0]; conn.send(new_method_return(msg))
            elif h.message_type == MessageType.method_call and m == "Notify":
                state["notes"].append(": ".join(x for x in msg.body[3:5] if x)); state["heads"].append((msg.body[0], msg.body[3])); conn.send(new_method_return(msg, "u", (1,)))
            elif h.message_type == MessageType.signal:
                state["sig"][m] = state["sig"].get(m, 0) + 1
            elif h.message_type == MessageType.method_return and h.fields.get(HeaderFields.reply_serial) in state.get("wait", {}):
                state["wait"][h.fields[HeaderFields.reply_serial]] = msg
        return bool(until and until())

    def call(addr, method, sig=None, body=()):
        serial = next(conn.outgoing_serial)
        state.setdefault("wait", {})[serial] = None
        conn.send(new_method_call(addr, method, sig, body), serial=serial)
        pump(5, lambda: state["wait"][serial] is not None)
        return state["wait"].pop(serial).body

    print("3b. Überschrift der Meldungen (Martin, 2026-12-31: „NiCo Tray“ stand doppelt)")
    import json as _json
    from nico.headline import LIMIT, split
    for lf in sorted((ROOT / "nico" / "static" / "lang").glob("*.json")):
        tx = _json.loads(lf.read_text(encoding="utf-8"))
        keys = ["tray.starting", "tray.noTray", "tray.updNone", "tray.updAvailable", "tray.updAuto", "tray.updRunning",
                "tray.updInterrupted", "tray.updNo", "tray.switchDone", "tray.switchFailed", "tray.quitRefused",
                "tray.selfUpdRunning", "tray.selfUpdDone", "tray.selfUpdFailed", "tray.selfUpdTerminal",
                "poweroff.failedBuild", "poweroff.started", "poweroff.unknownDesktop"]
        bad = [k for k in keys if not split(tx[k])[0] or len(split(tx[k])[0]) > LIMIT
               or split(tx[k])[0] in ("NiCo", tx["tray.title"])]
        check(f"{lf.stem}: jede Meldung hat eine eigene Überschrift", not bad, bad)
    check("kurze Meldung: nur Überschrift", split("NiCo wird gestartet …") == ("NiCo wird gestartet …", ""))
    print("4. Über D-Bus")
    check("ohne Tray-Wächter: wartet, statt sich zu beenden", early_alive, trayp.returncode)
    check("NiCo Tray meldet sich beim Tray an, sobald es ihn gibt",
          pump(10, lambda: state["bus"] is not None))
    bus = state["bus"]
    ia = DBusAddress("/StatusNotifierItem", bus_name=bus, interface="org.kde.StatusNotifierItem")
    ma = DBusAddress("/MenuBar", bus_name=bus, interface="com.canonical.dbusmenu")
    props_addr = DBusAddress("/StatusNotifierItem", bus_name=bus, interface="org.freedesktop.DBus.Properties")

    def menu_labels():
        _rev, layout = call(ma, "GetLayout", "iias", (0, -1, []))
        return {c[1][0]: c[1][1] for c in layout[2]}

    def n_color():
        """Colour of the N (centre pixel of the 48 px icon)."""
        icons = call(props_addr, "Get", "ss", ("org.kde.StatusNotifierItem", "IconPixmap"))[0][1]
        w, h, data = [x for x in icons if x[0] == 48][0]
        i = ((h // 2) * w + w // 2) * 4
        return tuple(data[i + 1:i + 4])

    def near(a, b, tol=40):
        return all(abs(x - y) <= tol for x, y in zip(a, b))
    from nico.tray.icon import COLORS

    items = menu_labels()
    check("Statuszeile: läuft nicht", items[1]["label"][1] == "NiCo läuft nicht", items[1])
    check("„NiCo beenden“ ausgegraut", items[4].get("enabled") == ("b", False), items[4])
    check("N grau", near(n_color(), COLORS["grey"]), n_color())

    (runtime / "nico").mkdir(exist_ok=True)
    (runtime / "nico" / "instance.json").write_text(json.dumps(
        {"pid": os.getpid(), "port": srv.server_address[1], "version": "9.9.9-test"}))
    pump(3.5)
    items = menu_labels()
    check("nach der Anmeldung: läuft", items[1]["label"][1] == "NiCo läuft (9.9.9-test)", items[1])
    check("„NiCo beenden“ wählbar", items[4].get("enabled") == ("b", True), items[4])
    check("N grün", near(n_color(), COLORS["green"]), n_color())
    check("Signale an das Tray", state["sig"].get("NewIcon", 0) >= 1 and state["sig"].get("LayoutUpdated", 0) >= 1,
          state["sig"])

    call(ma, "Event", "isvu", (4, "clicked", ("i", 0), 0))
    pump(3, lambda: state["notes"])
    check("Beenden abgelehnt → Grund als Benachrichtigung",
          any("NiCo bleibt offen" in n and "Rebuild" in n for n in state["notes"]), state["notes"])

    check("Überschrift wiederholt den Programmnamen nicht", state["heads"]
          and all(app == "NiCo Tray" and head not in (app, "") for app, head in state["heads"]), state["heads"])

    print("   N2: Bau anzeigen")
    def watch_n(color, seconds=4):
        """True when the N showed this colour within the time."""
        return pump(seconds, lambda: near(n_color(), COLORS[color]))
    JOB["precheck"] = True
    check("Vorab-Analyse: N gelb", watch_n("yellow"), n_color())
    check("Zeile „Analysing“", pump(4, lambda: menu_labels().get(7, {}).get("label", ("", ""))[1]
                                    == "NixOS-Rebuild läuft: Analysing"), menu_labels().get(7))
    JOB["precheck"] = False
    JOB["waiting"] = "sudo"
    check("wartet auf das Passwort: N rot …", watch_n("red"), n_color())
    check("… und gelb im Wechsel", watch_n("yellow"), n_color())
    check("Zeile „wartet auf dich“", pump(4, lambda: menu_labels().get(7, {}).get("label", ("", ""))[1]
                                      == "NiCo wartet auf dich: Passwort"), menu_labels().get(7))
    JOB["waiting"] = ""
    JOB["job"] = {"id": "j1", "running": True, "success": None, "acked": False,
                  "mode": "switch", "phase": "building"}
    check("Rebuild läuft: N gelb", watch_n("yellow"), n_color())
    check("… und blinkt (zwischendurch weiß)", pump(3, lambda: min(n_color()) > 200), n_color())
    check("Zeile mit Phase", pump(4, lambda: menu_labels().get(7, {}).get("label", ("", ""))[1]
                                  == "NixOS-Rebuild (switch) läuft: Building"), menu_labels().get(7))
    state["notes"].clear()
    JOB["job"] = dict(JOB["job"], running=False, success=False)
    check("Ende: Benachrichtigung „fehlgeschlagen“",
          pump(5, lambda: "NixOS-Rebuild (switch): fehlgeschlagen" in state["notes"]), state["notes"])
    check("N rot", watch_n("red"), n_color())
    JOB["job"] = dict(JOB["job"], acked=True)
    check("im Monitor gesehen: wieder grün", watch_n("green"), n_color())
    check("Zeile weg", 7 not in menu_labels())

    state["notes"].clear()
    up_file.write_text("active")
    check("nixos-upgrade läuft: N gelb", watch_n("yellow"), n_color())
    up_file.write_text("failed")
    check("nixos-upgrade gescheitert: Benachrichtigung",
          pump(5, lambda: "Automatisches Update (nixos-upgrade): fehlgeschlagen" in state["notes"]),
          state["notes"])
    check("N rot", watch_n("red"), n_color())
    up_file.write_text("inactive")
    check("Fehlschlag zurückgesetzt: grün", watch_n("green"), n_color())
    JOB["job"] = None

    # The panel starts anew (plasmashell restarted): the new watcher knows
    # nothing of the item, NiCo Tray announces itself again.
    state["bus"] = None
    conn.send_and_get_reply(message_bus.ReleaseName("org.kde.StatusNotifierWatcher"))
    time.sleep(0.5)
    conn.send_and_get_reply(message_bus.RequestName("org.kde.StatusNotifierWatcher"))
    check("Tray neu gestartet: NiCo Tray meldet sich wieder an",
          pump(10, lambda: state["bus"] is not None))

    second = subprocess.run([sys.executable, "-m", "nico.tray"], cwd=ROOT, env=env,
                            capture_output=True, text=True, timeout=20)
    check("zweiter NiCo Tray startet nicht", second.returncode == 0 and "läuft bereits" in second.stderr,
          (second.returncode, second.stderr))

    call(ma, "Event", "isvu", (6, "clicked", ("i", 0), 0))
    try:
        trayp.wait(5)
    except subprocess.TimeoutExpired:
        trayp.kill()
    check("„NiCo Tray beenden“ beendet ihn", trayp.returncode == 0, trayp.returncode)
    srv.shutdown()
    done()


# ── Parts 1 to 3 ────────────────────────────────────────────────────────────
xdg = Path(tempfile.mkdtemp(prefix="nico-xdg-"))
run = Path(tempfile.mkdtemp(prefix="nico-run-"))
os.environ["XDG_CONFIG_HOME"] = str(xdg)
os.environ["XDG_CACHE_HOME"] = str(Path(tempfile.mkdtemp(prefix="nico-cache-")))
os.environ["XDG_RUNTIME_DIR"] = str(run)
(xdg / "nico").mkdir(parents=True)
(xdg / "nico" / "settings.json").write_text(json.dumps({"language": "de"}), encoding="utf-8")

from nico import instance  # noqa: E402

print("1. Anmeldedatei")
f = run / "nico" / "instance.json"
check("liegt im Laufzeitverzeichnis", instance.instance_file() == f, instance.instance_file())
instance.write(8421, "1.2.3")
check("geschrieben", f.is_file())
check("nur für den Benutzer lesbar (Verzeichnis 700)", (f.parent.stat().st_mode & 0o777) == 0o700,
      oct(f.parent.stat().st_mode))
st = instance.read()
check("gelesen", st == {"pid": os.getpid(), "port": 8421, "version": "1.2.3",
                     "ui": "web"}, st)
dead = subprocess.Popen(["true"]); dead.wait()
f.write_text(json.dumps({"pid": dead.pid, "port": 8421, "version": "x"}))
check("toter Prozess = läuft nicht", instance.read() is None)
instance.remove()
check("fremde Datei bleibt liegen", f.is_file())
f.write_text("kaputt")
check("kaputte Datei = läuft nicht", instance.read() is None)
instance.write(8421, "1.2.3")
instance.remove()
check("eigene Datei entfernt", not f.exists())

from nico import server  # noqa: E402
exits = []
real_exit = os._exit
os._exit = lambda code=0: exits.append(code)
try:
    instance.write(8421, "1.2.3")
    server._exit_soon()
finally:
    os._exit = real_exit
check("Beenden/Neustart räumt sie weg", exits == [0] and not f.exists(), (exits, f.exists()))

print("\n2. Icon: das NiCo-Icon, nur das N in der Farbe des Zustands")
from nico.tray.icon import COLORS, Icons  # noqa: E402
ic = Icons()
check("Icon-Datei gefunden", ic.available)
def px48(color, x, y):
    d = [p for p in ic.pixmaps(color) if p[0] == 48][0][2]
    i = (y * 48 + x) * 4
    return tuple(d[i + 1:i + 4]), d[i]
def near(a, b, tol=40):
    return all(abs(u - v) <= tol for u, v in zip(a, b))
check("vier Größen", [p[0] for p in ic.pixmaps("grey")] == [16, 22, 32, 48])
for c in ("grey", "green", "yellow", "red"):
    check(f"N {c}", near(px48(c, 24, 24)[0], COLORS[c]), px48(c, 24, 24))
check("„white“ = Original: N weiß", min(px48("white", 24, 24)[0]) > 200, px48("white", 24, 24))
check("Hintergrund bleibt blau", px48("red", 2, 2) == px48("white", 2, 2), (px48("red", 2, 2), px48("white", 2, 2)))
# A gear piece (top, beside the N): unchanged white in every colour
top = px48("white", 30, 4)
check("Zahnrad-Stück oben bleibt weiß", min(top[0]) > 200 and px48("green", 30, 4) == top,
      (top, px48("green", 30, 4)))

print("\n2b. N2 ohne Bus: Phase im Status, Ablauf der Anzeige")
from nico.routes import rebuild as rb  # noqa: E402
rb._job = {"id": "x", "running": True, "events": [], "dropped": 0, "success": None, "acked": False,
           "mode": "switch", "hostname": "", "verbose": False, "started": 0, "finished": None, "phase": None}
for ev in ({"type": "phase", "phase": "evaluating", "active": True, "pkg": ""},
           {"type": "phase", "phase": "building", "active": True, "pkg": "hello"},
           {"type": "phase", "phase": "building", "active": False, "pkg": ""}):
    rb._job_append("x", f"data: {json.dumps(ev)}\n\n")
with rb._job_cv:
    pub = rb._job_public(rb._job)
check("Status nennt die zuletzt begonnene Phase", pub.get("phase") == "building", pub)
rb._job = None
from nico.server import create_app  # noqa: E402
_c = create_app().test_client()
check("Status: keine Vorab-Analyse", _c.get("/api/rebuild/status").get_json().get("precheck") is False)
check("Vorab-Analyse reserviert", rb.reserve("precheck") is None)
check("Status meldet die Vorab-Analyse", _c.get("/api/rebuild/status").get_json().get("precheck") is True)
rb.release()
check("danach wieder nicht", _c.get("/api/rebuild/status").get_json().get("precheck") is False)

from nico.tray.state import Watch  # noqa: E402
from nico.tray import app as napp  # noqa: E402
txs = napp.texts()
w = Watch(lambda k, *a: napp.t(txs, k, *a))
J = lambda **kw: dict({"id": "a", "running": True, "success": None, "acked": False, "mode": "switch",
                       "phase": None}, **kw)
v = w.update(True, J(), "inactive")
check("läuft ohne Phase: gelb, blinkt", (v.color, v.blink, v.line) == ("yellow", True, "NixOS-Rebuild (switch) läuft …"), v)
v = w.update(True, None, "inactive", waiting="sudo")
check("wartet auf das Passwort: gelb/rot im Wechsel",
      (v.color, v.blink, v.blink_color, v.line) == ("yellow", True, "red", "NiCo wartet auf dich: Passwort"), v)
v = w.update(True, None, "inactive", precheck=True, waiting="question")
check("Rückfrage geht der Vorab-Analyse vor", v.blink_color == "red" and v.line == "NiCo wartet auf dich: Rückfrage", v)
v = w.update(True, None, "inactive", precheck=True)
check("Vorab-Analyse: gelb, blinkt, Analysing",
      (v.color, v.blink, v.blink_color, v.line, v.notes)
      == ("yellow", True, "white", "NixOS-Rebuild läuft: Analysing", []), v)
v = w.update(True, J(phase="fetching"), "inactive")
check("mit Phase", v.line == "NixOS-Rebuild (switch) läuft: Fetching", v.line)
v = w.update(True, J(running=False, success=True), "inactive")
check("Erfolg: grün + Benachrichtigung", v.color == "green" and v.notes == ["NixOS-Rebuild (switch): erfolgreich"], v)
v = w.update(True, J(running=False, success=True), "inactive")
check("Benachrichtigung nur einmal", v.notes == [], v.notes)
w.update(True, J(id="b", mode="dryrun"), "inactive")
v = w.update(True, J(id="b", mode="dryrun", running=False, success=False), "inactive")
check("Dry-Run gescheitert: meldet, aber nicht rot",
      v.color == "green" and v.notes == ["Dry-Run: Fehler gefunden"], v)
v = w.update(True, J(id="c", running=False, success=False), "inactive")
check("Fehlschlag vor dem Start des Trays: rot, aber keine Benachrichtigung",
      v.color == "red" and v.notes == [], v)
v = w.update(False, None, "inactive")
check("ohne NiCo: grau", v.color == "grey", v)
w.update(False, None, "activating")
v = w.update(False, None, "failed")
check("nixos-upgrade ohne NiCo: rot + Benachrichtigung",
      v.color == "red" and v.notes == ["Automatisches Update (nixos-upgrade): fehlgeschlagen"], v)
v = w.update(False, None, "failed")
check("bleibt rot", v.color == "red" and v.notes == [], v)
v = w.update(True, J(id="d", running=False, success=True), "failed")
check("Erfolg eines Rebuilds danach: wieder grün", v.color == "green", v)
w2 = Watch(lambda k, *a: napp.t(txs, k, *a))
check("altes „failed“ beim Start des Trays: nicht rot", w2.update(False, None, "failed").color == "grey")
v = w.update(True, None, "inactive", pending=True)
check("nächster Start anders: gelb ruhig mit Zeile (b2)",
      (v.color, v.blink, v.line) == ("yellow", False, napp.t(txs, "tray.pending")), v)
v = w.update(True, J(id="p", phase="building"), "inactive", pending=True)
check("… ein laufender Bau geht vor (blinkt)", v.blink and "Building" in v.line, v)
v = w.update(True, J(id="p", running=False, success=False), "inactive", pending=True)
check("… ein Fehlschlag geht vor (rot)", v.color == "red", v)
import tempfile as _tf  # noqa: E402
from nico.tray import state as _st  # noqa: E402
_d = Path(_tf.mkdtemp(prefix="nico-gen-"))
(_d / "gen1").mkdir(); (_d / "gen2").mkdir()
(_d / "current").symlink_to(_d / "gen1"); (_d / "next").symlink_to(_d / "gen1")
_st.CURRENT_SYSTEM, _st.NEXT_SYSTEM = str(_d / "current"), str(_d / "next")
check("gleiches System: nichts wartet", not _st.next_start_differs())
(_d / "next").unlink(); (_d / "next").symlink_to(_d / "gen2")
check("anderes System beim nächsten Start: wartet", _st.next_start_differs())
_st.NEXT_SYSTEM = str(_d / "fehlt")
check("ohne Profil: nichts wartet", not _st.next_start_differs())
v = w.update(True, J(id="e", mode="generation-switch"), "")
check("Zeitmaschine benannt", v.line == "Generation aktivieren läuft …", v.line)
v = w.update(True, J(id="f", mode="selfupdate"), "")
check("Aktualisieren benannt", v.line == "NiCo aktualisieren läuft …", v.line)

print("\n3. Texte und Menü")
from nico.tray import app  # noqa: E402
keys = ["tray.title", "tray.statusRunning", "tray.statusStopped", "tray.open", "tray.quitNico",
        "tray.quit", "tray.starting", "tray.quitRefused", "tray.noTray", "tray.alreadyRunning",
        "errors.ERR_TRAY_NO_ANSWER", "errors.ERR_TRAY_UNSAVED", "tray.jobRebuild",
        "tray.jobGeneration", "tray.jobUpgrade", "tray.running", "tray.runningPhase", "tray.done",
        "tray.failed", "tray.waiting", "tray.waitSudo", "tray.waitQuestion",
        "tray.pending", "tray.switchNow", "tray.switching", "tray.switchDone", "tray.switchFailed"]
for p in sorted(app.LANG_DIR.glob("*.json")):
    data = json.loads(p.read_text(encoding="utf-8"))
    missing = [k for k in keys if not str(data.get(k, "")).strip()]
    check(f"{p.stem}: alle Tray-Texte", not missing, missing)
tx = app.texts()
check("Sprache aus den NiCo-Einstellungen", tx.get("tray.open") == "NiCo öffnen", tx.get("tray.open"))
m = dict(app.menu_items(tx, None))
check("ohne NiCo: Statuszeile + Beenden aus", m[app.M_STATUS]["label"][1] == "NiCo läuft nicht"
      and m[app.M_QUIT_NICO]["enabled"] == ("b", False))
m = dict(app.menu_items(tx, {"pid": 1, "port": 8421, "version": "0.31.0"}))
check("mit NiCo: Version in der Statuszeile", m[app.M_STATUS]["label"][1] == "NiCo läuft (0.31.0)",
      m[app.M_STATUS])
check("Grund einer Ablehnung eingesetzt",
      app.t(tx, "tray.quitRefused", "X") == "NiCo bleibt offen: X")

# Part 4 in a session bus of its own.
dbus = shutil.which("dbus-run-session")
if not dbus:
    check("dbus-run-session vorhanden (shell.nix: pkgs.dbus)", False)
    done()
env = dict(os.environ, TRAY_TEST_BUS="1")
for k in ("DBUS_SESSION_BUS_ADDRESS",):
    env.pop(k, None)
print()
r = subprocess.run([dbus, "--", sys.executable, __file__], env=env, capture_output=True,
                   text=True, timeout=120)
print(r.stdout, end="")
if r.returncode != 0:
    print(r.stderr[-2000:])
    FAILS.append("Teil 4 über D-Bus")
done()
