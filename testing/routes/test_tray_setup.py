#!/usr/bin/env python3
"""NiCo Tray einbinden (manifest 0.31.0, N5).

Entscheidungen Martin 2026-12-20:
  - Schalter „NiCo Tray verwenden“ in den NiCo-Einstellungen: an = Start bei
    der Anmeldung (Datei in ~/.config/autostart/) und jetzt; aus = beenden,
    Datei weg. Ohne feste Installation nur „jetzt starten“.
  - Pro Rechner: Nur auf Klick / Bei der Anmeldung fragen / automatisch
    installieren. Seit 2026-12-21 in den App-Settings dieses Rechners, nicht
    mehr in config.json (versioniert: jede Änderung hieß hochladen und auf dem
    anderen Rechner holen); ein alter Wert dort wird übernommen und entfernt.
  - Ohne Update-Dienst: ein Eintrag im Tray, der NiCo öffnet.
  - Nach „NiCo aktualisieren“ startet NiCo Tray neu.
  - GNOME: Hinweis, wenn AppIndicator fehlt (nur mit Updates an).

1. Einstellung pro Rechner (autoupgrade.mode, /api/autoupgrade/mode)
1b. config.json bleibt unberührt: Einstellung, Validator-Lauf; alter Wert
    übernommen und beim nächsten Schreiben entfernt
2. Start bei der Anmeldung (tray/setup.py, /api/tray)
3. Laufendes Tray beenden – nur ein echtes
4. Neustart nach einem Update
5. Tray-Verhalten je Einstellung (Attrappe statt D-Bus)
6. Validator gnome_tray_appindicator
7. Oberfläche: Elemente und Texte

Lauf: nix-shell shell.nix --run "python testing/routes/test_tray_setup.py"
"""
import json, os, subprocess, sys, tempfile, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

home = Path(tempfile.mkdtemp(prefix="nico-home-"))
os.environ["HOME"] = str(home)
os.environ["XDG_CONFIG_HOME"] = str(home / ".config")
os.environ["XDG_CACHE_HOME"] = str(home / ".cache")
os.environ["XDG_STATE_HOME"] = str(home / ".local" / "state")
os.environ["XDG_RUNTIME_DIR"] = str(home / "run")
(home / "run").mkdir()
cfg = home / "cfg"
cfg.mkdir()
(home / ".config" / "nico").mkdir(parents=True)
(home / ".config" / "nico" / "settings.json").write_text(
    json.dumps({"nixos_config_dir": str(cfg), "language": "de", "git_sync": False}), encoding="utf-8")
(cfg / "configuration.nix").write_text("{ ... }: { }\n", encoding="utf-8")

from nico import autoupgrade, server, validator  # noqa: E402
from nico.tray import setup  # noqa: E402

fails = []
def check(label, cond, got=None):
    print(("  OK   " if cond else "  FAIL ") + label + ("" if cond or got is None else f"  (war: {got})"))
    if not cond: fails.append(label)

app = server.create_app()
client = app.test_client()
page = client.get("/").get_data(as_text=True)
import re  # noqa: E402
token = re.search(r'<meta name="csrf-token" content="([^"]+)"', page).group(1)
H = {"X-CSRF-Token": token}


print("1. Einstellung pro Rechner")
check("Standard: fragen", autoupgrade.mode(str(cfg), "laptop") == "ask")
autoupgrade.set_mode(str(cfg), "laptop", "auto")
autoupgrade.set_mode(str(cfg), "desktop", "click")
check("jeder Rechner für sich", (autoupgrade.mode(str(cfg), "laptop"),
                                 autoupgrade.mode(str(cfg), "desktop")) == ("auto", "click"))
app_s = json.loads((home / ".config" / "nico" / "settings.json").read_text(encoding="utf-8"))
check("steht in den App-Settings", app_s.get("auto_update_mode") == {"laptop": "auto", "desktop": "click"},
      app_s.get("auto_update_mode"))
check("nicht in config.json", not (cfg / "config.json").exists()
      or "auto_update_mode" not in (cfg / "config.json").read_text(encoding="utf-8"))
try:
    autoupgrade.set_mode(str(cfg), "laptop", "immer")
    check("unbekannter Wert abgelehnt", False)
except ValueError:
    check("unbekannter Wert abgelehnt", True)
from nico import config_manager, core  # noqa: E402
config_manager.save_app_settings({"auto_update_mode": {"laptop": "kaputt"}})
check("kaputter Wert: Standard", autoupgrade.mode(str(cfg), "laptop") == "ask")
me = validator.running_host()
config_manager.save_app_settings({"auto_update_mode": {}})
d = client.get("/api/autoupgrade/mode").get_json()
check("GET: dieser Rechner und sein Wert", d == {"host": me, "mode": "ask"}, d)
r = client.post("/api/autoupgrade/mode", json={"mode": "click"}, headers=H)
check("POST: gespeichert", r.status_code == 200 and r.get_json()["mode"] == "click", r.get_json())
check("… nur für diesen Rechner", autoupgrade.mode(str(cfg), "laptop") == "ask")
r = client.post("/api/autoupgrade/mode", json={"mode": "x"}, headers=H)
check("POST unbekannt: 400", r.status_code == 400)
r = client.post("/api/autoupgrade/mode", json={"mode": "auto"})
check("POST ohne Token: abgelehnt", r.status_code in (400, 403))


print("\n1b. config.json bleibt unberührt")
config_manager.save_app_settings({"auto_update_mode": {}})
(cfg / "hosts" / "a").mkdir(parents=True); (cfg / "hosts" / "b").mkdir(parents=True)
(cfg / "hosts" / "a" / "default.nix").write_text("{ ... }: { }\n", encoding="utf-8")
(cfg / "hosts" / "b" / "default.nix").write_text("{ ... }: { }\n", encoding="utf-8")
(cfg / "config.json").write_text(json.dumps(
    {"hosts_dir": "hosts", "auto_update_mode": {me: "auto", "other": "click"},
     "host_checks": {me: {"at": "x", "fp": "y", "result": "ok"}}}, indent=2), encoding="utf-8")
before = (cfg / "config.json").read_text(encoding="utf-8")
check("alter Wert aus config.json gilt", autoupgrade.mode(str(cfg), me) == "auto")
core.run_enabled_validation(str(cfg), config_manager.load_config(str(cfg)), host=None, build_here=True)
check("Validator-Lauf schreibt config.json nicht", (cfg / "config.json").read_text(encoding="utf-8") == before)
r = client.post("/api/autoupgrade/mode", json={"mode": "click"}, headers=H)
check("Umstellen schreibt config.json nicht", (cfg / "config.json").read_text(encoding="utf-8") == before)
check("eigener Wert geht vor", autoupgrade.mode(str(cfg), me) == "click")
config_manager.save_app_settings({"auto_update_mode": {}})
config_manager.save_config_settings(str(cfg), {"push_after_save": False})
after = json.loads((cfg / "config.json").read_text(encoding="utf-8"))
check("nächstes Schreiben entfernt beide Einträge",
      "auto_update_mode" not in after and "host_checks" not in after, sorted(after))
check("… und übernimmt den Wert dieses Rechners", autoupgrade.mode(str(cfg), me) == "auto")
check("Regel host_checks_pending entfernt",
      "host_checks_pending" not in {r.id for r in validator.ALL_RULES})


print("\n2. Start bei der Anmeldung")
started, stopped = [], []
setup.start = lambda: started.append(1)
orig_stop = setup.stop
setup.stop = lambda: stopped.append(1) or True
check("ohne Installation: kein fester Befehl", setup.stable_command() is None or
      str(setup.stable_command()).startswith("/run/current-system"), setup.stable_command())
setup_cmds = setup.stable_commands
setup.stable_commands = lambda: [home / ".nix-profile" / "bin" / "nico-tray"]
d = client.get("/api/tray").get_json()
check("GET ohne Installation: kein Autostart möglich", d["can_autostart"] is False and not d["autostart"], d)
d = client.post("/api/tray", json={"on": True}, headers=H).get_json()
check("an ohne Installation: nur jetzt gestartet, keine Datei",
      started == [1] and not setup.autostart_file().exists(), (d, started))
bin_ = home / ".nix-profile" / "bin"
bin_.mkdir(parents=True)
(bin_ / "nico-tray").write_text("#!/bin/sh\n", encoding="utf-8")
d = client.post("/api/tray", json={"on": True}, headers=H).get_json()
f = home / ".config" / "autostart" / "nico-tray.desktop"
check("an: Datei in ~/.config/autostart", f.is_file() and d["autostart"] and d["can_autostart"], d)
text = f.read_text(encoding="utf-8")
check("… startet den festen Befehl", f"Exec={bin_ / 'nico-tray'}\n" in text, text)
check("… und das Tray jetzt", len(started) == 2)
d = client.post("/api/tray", json={"on": False}, headers=H).get_json()
check("aus: Datei weg, Tray beendet", not f.exists() and not d["autostart"] and stopped == [1], d)
check("aus ohne Datei: kein Fehler", setup.set_autostart(False))
setup.stop = orig_stop


print("\n3. Laufendes Tray beenden")
check("ohne Ankündigung: keins", setup.running_pid() is None)
setup.announce()
check("eigener Prozess ist kein Tray: nie ein Signal", setup.running_pid() is None)
setup.withdraw()
check("Ankündigung zurückgenommen", not setup.pid_file().exists())
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)", "nico.tray"])
setup.pid_file().write_text(json.dumps({"pid": child.pid}), encoding="utf-8")
check("echtes Tray erkannt", setup.running_pid() == child.pid, setup.running_pid())
check("beenden: Signal gesendet", setup.stop())
try:
    child.wait(5)
    check("… Prozess beendet", True)
except subprocess.TimeoutExpired:
    child.kill()
    check("… Prozess beendet", False)


print("\n4. Neustart nach einem Update")
orig = (setup.stable_command, setup.store_of, setup.own_store)
setup.stable_command = lambda: Path("/x/bin/nico-tray")
stores = {"now": "/nix/store/aaa-nico"}
setup.store_of = lambda p: stores["now"]
setup.own_store = lambda: "/nix/store/aaa-nico"
check("gleiche Version: kein Neustart", setup.newer_installed("/nix/store/aaa-nico") is None)
stores["now"] = "/nix/store/bbb-nico"
check("installierte Version gewechselt: Neustart", setup.newer_installed("/nix/store/aaa-nico") == "/x/bin/nico-tray")
check("aus nix run / Ordner gestartet: nie", setup.newer_installed(None) is None)
setup.own_store = lambda: "/nix/store/ccc-nico"
check("lief nicht vom installierten: nie", setup.newer_installed("/nix/store/aaa-nico") is None)
setup.stable_command, setup.store_of, setup.own_store = orig


print("\n5. Tray je Einstellung")
from nico.tray import app as tray_app, dbus_tray, update  # noqa: E402
de = json.loads((ROOT / "nico/static/lang/de.json").read_text(encoding="utf-8"))  # outside-config
class FakeTray:
    def __init__(self, *a, **k): self.notes, self.menu = [], []
    def notify(self, title, body, actions=None, on_action=None): self.notes.append((body, actions))
    def set_menu(self, items): self.menu = items
    def set_tooltip(self, *a): pass
    def set_icon(self, *a, **k): pass
dbus_tray.Tray = FakeTray
ta = tray_app.TrayApp()
checks, installs = [], []
ta.start_check = lambda manual: checks.append(manual)
ta.start_install = lambda: installs.append(1)
update.unit_known = lambda: True
ta._mode = lambda: "click"
ta._restart_if_updated = lambda: None
ta.tick()
check("Nur auf Klick: beim Start keine Suche", ta.upd_known and checks == [], checks)
ta.upd_known = False; ta._since_unit = tray_app.UNIT_RECHECK
ta._mode = lambda: "ask"
ta.tick()
check("Fragen: beim Start gesucht", checks == [False], checks)
ta._checked(update.Result("available", 2), manual=False)
check("Fragen: Meldung mit Knöpfen, nichts installiert",
      ta.tray.notes[-1][1] is not None and installs == [], ta.tray.notes[-1])
ta._mode = lambda: "auto"
ta._checked(update.Result("available", 2), manual=False)
check("Automatisch: installiert ohne Frage", installs == [1] and ta.tray.notes[-1][1] is None, ta.tray.notes[-1])
check("… und sagt es", "2" in ta.tray.notes[-1][0] and "installiert" in ta.tray.notes[-1][0], ta.tray.notes[-1])
ta._checked(update.Result("available", 2), manual=True)
check("Automatisch, aber selbst gesucht: fragt", installs == [1] and ta.tray.notes[-1][1] is not None)
items = dict(tray_app.menu_items(de, None, offer=True))
check("ohne Dienst: Eintrag „einschalten … (öffnet NiCo)“",
      items[tray_app.M_UPD_OFFER]["label"][1] == de["tray.updOffer"]
      and "enabled" not in items[tray_app.M_UPD_OFFER], items.get(tray_app.M_UPD_OFFER))
check("… nicht neben den Update-Einträgen",
      tray_app.M_UPD_OFFER not in dict(tray_app.menu_items(de, None, None, {"line": None}, offer=True)))
opened = []
ta.show = lambda: opened.append(1)
ta.click(tray_app.M_UPD_OFFER)
check("… Klick öffnet NiCo", opened == [1])


print("\n6. Validator gnome_tray_appindicator")
def run(text):
    d = Path(tempfile.mkdtemp(prefix="nico-gn-"))
    (d / "configuration.nix").write_text(text, encoding="utf-8")
    return validator._rule_gnome_tray_appindicator(str(d), {}, False)
GN = "  services.desktopManager.gnome.enable = true;\n"
UP = "  system.autoUpgrade.enable = true;\n"
found = run("{ pkgs, ... }: {\n" + GN + UP + "}\n")
check("GNOME + Updates ohne Erweiterung: Hinweis",
      len(found) == 1 and found[0].severity == "info", found)
check("… mit Text", found and found[0].message_key == "validator.f.gnome_tray_appindicator")
check("mit Erweiterung: nichts", run("{ pkgs, ... }: {\n" + GN + UP +
      "  environment.systemPackages = [ pkgs.gnomeExtensions.appindicator ];\n}\n") == [])
check("ohne Updates: nichts (stört sonst jeden GNOME-Nutzer)", run("{ ... }: {\n" + GN + "}\n") == [])
check("KDE + Updates: nichts", run("{ ... }: {\n  services.desktopManager.plasma6.enable = true;\n"
                                   + UP + "}\n") == [])
rule = validator.RULE_MAP.get("gnome_tray_appindicator")
check("Regel eingetragen, nur Hinweis (eine Warnung hielte das Update an)",
      rule is not None and rule.severity == "info" and "gnome_tray_appindicator" in validator._RULE_FNS)


print("\n7. Oberfläche")
for el in ('id="setting-tray"', 'id="setting-tray-note"', 'id="auto-update-mode-select"',
           'value="click"', 'value="ask"', 'value="auto"'):
    check(f"index.html: {el}", el in page)
js = (ROOT / "nico/static/js/admin.js").read_text(encoding="utf-8")  # outside-config
check("admin.js spricht /api/tray und /api/autoupgrade/mode", "'/api/tray'" in js and "'/api/autoupgrade/mode'" in js)
check("Rechnername in der Zeile", "t('admin.settings.autoUpdateMode', d.host" in js)

print()
if fails:
    print(f"{len(fails)} Prüfung(en) fehlgeschlagen.")
    sys.exit(1)
print("Alle Prüfungen bestanden.")
