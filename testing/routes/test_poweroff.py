#!/usr/bin/env python3
"""Herunterfahren während eines Rebuilds (manifest N5b, Martin 2026-12-21).

  1. Befehl je Desktop (XDG_CURRENT_DESKTOP), über die Sitzungsverwaltung;
     unbekannter Desktop oder fehlendes Werkzeug → keiner
  2. Keine Sperre gegen das Herunterfahren mehr (KDE meldet erst ab und
     prüft sie danach → schwarzer Bildschirm; Martin 2026-12-21)
  3. NiCo: „danach herunterfahren“ nur bei laufendem Rebuild; Erfolg →
     Herunterfahren angefragt, die Meldung kommt vor „done“;
     Fehlschlag → nicht heruntergefahren, Meldung; unbekannter Desktop → Meldung
  4. Rebuild im Terminal fährt über denselben Weg herunter, nicht mit sudo shutdown
  5. NiCo Tray: Menüeintrag mit Häkchen nur während eines Baus, „erneut
     installieren“; Meldung beim Start eines Updates mit „Danach
     herunterfahren“; Merkdatei für ein abgebrochenes Update

Lauf: nix-shell shell.nix --run "python testing/routes/test_poweroff.py"
"""
import json, os, re, sys, tempfile, threading, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

home = Path(tempfile.mkdtemp(prefix="nico-home-"))
os.environ["HOME"] = str(home)
os.environ["XDG_CONFIG_HOME"] = str(home / ".config")
os.environ["XDG_CACHE_HOME"] = str(home / ".cache")
os.environ["XDG_RUNTIME_DIR"] = str(home / "run")
(home / "run").mkdir()
cfg = home / "cfg"; cfg.mkdir()
(home / ".config" / "nico").mkdir(parents=True)
(home / ".config" / "nico" / "settings.json").write_text(
    json.dumps({"nixos_config_dir": str(cfg), "language": "de", "git_sync": False}), encoding="utf-8")
(cfg / "configuration.nix").write_text("{ ... }: { }\n", encoding="utf-8")

from nico import poweroff  # noqa: E402

FAILS = []
def check(label, cond, got=None):
    print(("  OK   " if cond else "  FAIL ") + label + ("" if cond or got is None else f"  (war: {got})"))
    if not cond: FAILS.append(label)

DE = json.loads((ROOT / "nico/static/lang/de.json").read_text(encoding="utf-8"))

print("1. Befehl je Desktop")
fake = home / "bin"; fake.mkdir()
for tool in ("busctl", "gnome-session-quit", "xfce4-session-logout", "cinnamon-session-quit"):
    (fake / tool).write_text("#!/bin/sh\n"); (fake / tool).chmod(0o755)
old_path = os.environ["PATH"]
os.environ["PATH"] = str(fake)
check("KDE: über org.kde.Shutdown", (poweroff.command("KDE") or [])[:4] ==
      ["busctl", "--user", "call", "org.kde.Shutdown"], poweroff.command("KDE"))
check("GNOME (ubuntu:GNOME): ohne --force",
      poweroff.command("ubuntu:GNOME") == ["gnome-session-quit", "--power-off", "--no-prompt"])
check("Cinnamon (X-Cinnamon)", (poweroff.command("X-Cinnamon") or [None])[0] == "cinnamon-session-quit")
check("XFCE", poweroff.command("XFCE") == ["xfce4-session-logout", "--halt"])
check("Sway: keiner", poweroff.command("sway") is None)
check("MATE ohne Werkzeug: keiner", poweroff.command("MATE") is None)
check("kein Befehl erzwingt etwas",
      not any("--force" in (poweroff.command(d) or []) for d in ("KDE", "GNOME", "XFCE", "X-Cinnamon")))
os.environ["XDG_CURRENT_DESKTOP"] = "sway"
check("power_off bei unbekanntem Desktop: Code", poweroff.power_off() == "ERR_POWEROFF_DESKTOP")
os.environ["PATH"] = old_path

print("\n2. Keine Sperre")
check("poweroff.py ohne Inhibitor", not hasattr(poweroff, "Inhibitor"))
src_all = "".join((ROOT / f).read_text(encoding="utf-8") for f in
                  ("nico/routes/rebuild.py", "nico/tray/app.py", "nico/poweroff.py"))
check("kein Inhibit-Aufruf bei logind", '"Inhibit"' not in src_all and "Inhibitor(" not in src_all)
check("Sperr-Text entfernt", "poweroff.inhibitWhy" not in DE)

print("\n3. NiCo: Rebuild-Job")
from nico import server  # noqa: E402
from nico.routes import rebuild  # noqa: E402
app = server.create_app()
client = app.test_client()
token = re.search(r'<meta name="csrf-token" content="([^"]+)"', client.get("/").get_data(as_text=True)).group(1)
H = {"X-CSRF-Token": token}

asked = []
rebuild._poweroff.power_off = lambda: asked.append(1) or None

def run_job(mode, success, set_flag=None):
    gate = threading.Event()
    def gen():
        yield 'data: {"type": "output", "line": "x"}\n\n'
        gate.wait(5)
        yield f'data: {{"type": "done", "success": {"true" if success else "false"}}}\n\n'
    asked.clear()
    rebuild._start_job(gen, mode=mode, hostname="h")
    time.sleep(0.2)
    r = client.post("/api/rebuild/poweroff-after", json={"on": True}, headers=H) if set_flag else None
    gate.set()
    for _ in range(50):
        if not rebuild.job_running():
            break
        time.sleep(0.1)
    with rebuild._job_cv:
        events = list(rebuild._job["events"])
    return r, events

r = client.post("/api/rebuild/poweroff-after", json={"on": True}, headers=H)
check("ohne laufenden Rebuild: abgelehnt", r.status_code == 409, r.status_code)
r = client.post("/api/rebuild/poweroff-after", json={"on": True})
check("ohne Token: abgelehnt", r.status_code in (400, 403))

r, ev = run_job("switch", True, set_flag=True)
check("Rebuild: „danach herunterfahren“ angenommen", r.status_code == 200, r.get_json())
check("Erfolg: Herunterfahren angefragt", asked == [1])
kinds = [json.loads(e[6:]).get("type") for e in ev]
check("Meldung kommt vor „done“", "poweroff" in kinds and kinds.index("poweroff") < kinds.index("done"), kinds)
note = json.loads(ev[kinds.index("poweroff")][6:])
check("Meldung: wird heruntergefahren", note.get("ok") is True and note.get("message_key") == "poweroff.started", note)

r, ev = run_job("switch", False, set_flag=True)
kinds = [json.loads(e[6:]).get("type") for e in ev]
note = json.loads(ev[kinds.index("poweroff")][6:]) if "poweroff" in kinds else {}
check("Fehlschlag: nicht heruntergefahren", asked == [])
check("Fehlschlag: Meldung", note.get("message_key") == "poweroff.failedBuild", note)

r, ev = run_job("switch", True, set_flag=False)
check("ohne Wunsch: kein Herunterfahren, keine Meldung",
      asked == [] and not any('"type": "poweroff"' in e for e in ev))

r, ev = run_job("dryrun", True, set_flag=True)
check("Dry-Run: „danach herunterfahren“ abgelehnt", r.status_code == 409, r.status_code)

rebuild._poweroff.power_off = lambda: "ERR_POWEROFF_DESKTOP"
r, ev = run_job("boot", True, set_flag=True)
kinds = [json.loads(e[6:]).get("type") for e in ev]
note = json.loads(ev[kinds.index("poweroff")][6:]) if "poweroff" in kinds else {}
check("unbekannter Desktop: Meldung mit Namen",
      note.get("message_key") == "poweroff.unknownDesktop" and note.get("params"), note)
with rebuild._job_cv:
    pub = rebuild._job_public(rebuild._job)
check("Status nennt Möglichkeit und Wunsch", "can_poweroff" in pub and "poweroff_after" in pub, pub)

print("\n4. Rebuild im Terminal")
src = (ROOT / "nico/routes/rebuild.py").read_text(encoding="utf-8")
check("kein sudo shutdown mehr", "sudo shutdown" not in src)
check("über nico.poweroff", "-m nico.poweroff" in src)

print("\n5. NiCo Tray")
from nico.tray import app as tapp, update as upd  # noqa: E402
tx = tapp.texts()
ids = lambda items: [i for i, _ in items]
m = tapp.menu_items(tx, None)
check("ohne Bau: kein Eintrag", tapp.M_POWEROFF not in ids(m))
m = dict(tapp.menu_items(tx, None, poweroff=True))
check("während des Baus: Eintrag mit Häkchen",
      m[tapp.M_POWEROFF]["label"][1] == DE["poweroff.after"]
      and m[tapp.M_POWEROFF]["toggle-type"][1] == "checkmark"
      and m[tapp.M_POWEROFF]["toggle-state"][1] == 1)
m = dict(tapp.menu_items(tx, None, poweroff=False))
check("… ohne Häkchen", m[tapp.M_POWEROFF]["toggle-state"][1] == 0)
m = dict(tapp.menu_items(tx, None, retry=True))
check("abgebrochenes Update: „erneut installieren“", m[tapp.M_UPD_RETRY]["label"][1] == DE["tray.updRetryBtn"])

class FakeTray:
    def __init__(self): self.notes = []
    def notify(self, title, body, actions=None, on_action=None):
        self.notes.append((body, actions, on_action))
    def set_menu(self, *a, **k): pass
    def set_icon(self, *a, **k): pass
    def set_tooltip(self, *a, **k): pass
ta = tapp.TrayApp.__new__(tapp.TrayApp)
ta.tx, ta.tray = tx, FakeTray()
ta._upgrade_since, ta.poweroff_after, ta._since_poll = None, False, 0.0
import nico.tray.state as tstate
tstate.upgrade_state = lambda: "activating"
ta._log_upgrade()
body, actions, on_action = ta.tray.notes[-1] if ta.tray.notes else ("", None, None)
check("Update startet: kurze Meldung", body == DE["tray.updRunning"], body)
check("… mit Knopf „Danach herunterfahren“", actions == [("poweroff", DE["tray.poweroffAfterBtn"])], actions)
on_action("poweroff")
check("Knopf setzt den Wunsch", ta.poweroff_after is True)
off = []
ta._poweroff = lambda ok: off.append(ok)
upd.clear_mark = lambda: None
tstate.upgrade_state = lambda: "inactive"
ta._log_upgrade()
check("Update fertig: herunterfahren angefragt", off == [True], off)
check("… Wunsch zurückgesetzt", ta.poweroff_after is False)
import importlib; importlib.reload(upd)

upd.mark_started(next_system="/nix/store/alt-system")
check("Merkdatei angelegt", upd.marker_file().exists())
check("läuft noch: nicht abgebrochen",
      upd.interrupted(running=lambda: True, ran_this_boot=lambda: False, next_system="/nix/store/alt-system") is False
      and upd.marker_file().exists())
check("nach Neustart, System unverändert: abgebrochen",
      upd.interrupted(running=lambda: False, ran_this_boot=lambda: False, next_system="/nix/store/alt-system"))
check("… Merkdatei bleibt bis zum Erfolg", upd.marker_file().exists())
check("neues System: fertig geworden, Merkdatei weg",
      upd.interrupted(running=lambda: False, ran_this_boot=lambda: False, next_system="/nix/store/neu") is False
      and not upd.marker_file().exists())
upd.mark_started(next_system="/nix/store/alt-system")
check("in diesem Start beendet: nicht abgebrochen, Merkdatei weg",
      upd.interrupted(running=lambda: False, ran_this_boot=lambda: True, next_system="/nix/store/alt-system") is False
      and not upd.marker_file().exists())
check("ohne Merkdatei: nichts", upd.interrupted(running=lambda: False, ran_this_boot=lambda: False) is False)

print()
if FAILS:
    print(f"{len(FAILS)} FEHLER"); sys.exit(1)
print("Alle Prüfungen bestanden.")
