"""Browser-Test: NiCo Tray gibt „NiCo aktualisieren“ an die laufende NiCo ab.

Martin, 2026-12-25: läuft NiCo, startet der Tray das Update nicht selbst
(es könnte neben einem Rebuild laufen), sondern öffnet NiCo mit
?do=selfupdate – dort kommt die Frage des Hilfe-Menüs, das Update läuft im
Monitor.

Geprüft:
  1. /?do=selfupdate öffnet die Frage mit der Quelle des Profils
  2. die Adresse ist danach wieder schlicht (kein zweites Mal beim Neuladen)
  3. Abbrechen: kein Update gestartet
  4. ohne ?do=… keine Frage

Ein nachgebautes `nix` liefert den Profil-Eintrag; der Server läuft im
Testprozess und hält sich für eine NiCo aus dem Nix-Store.
"""
import json, os, pathlib, sys, tempfile, threading, time
ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

xdg = pathlib.Path(tempfile.mkdtemp(prefix="nico-xdg-"))
cfg = pathlib.Path(tempfile.mkdtemp(prefix="nico-cfg-"))
os.environ["XDG_CONFIG_HOME"] = str(xdg)
os.environ["XDG_CACHE_HOME"] = str(xdg / "cache")
(xdg / "nico").mkdir(parents=True)
(xdg / "nico" / "settings.json").write_text(json.dumps(
    {"nixos_config_dir": str(cfg), "language": "de", "options_asked": True, "git_sync": False,
     "git_status_only": False, "read_host_profile": True}), encoding="utf-8")
(cfg / "config.json").write_text(json.dumps({"hosts_dir": "hosts"}), encoding="utf-8")

STORE = "/nix/store/aaaa-nico-0.36.0"
bindir = pathlib.Path(tempfile.mkdtemp(prefix="nico-fakenix-"))
(bindir / "nix").write_text(
    "#!/bin/sh\ncase \"$*\" in *\"profile list --json\"*) printf '%s' '"
    + json.dumps({"elements": {"nico": {"originalUrl": "github:DSpayreR6/nico",
                                        "storePaths": [STORE]}}})
    + "';; *\"profile upgrade\"*) echo UPGRADE >> " + str(bindir / "calls") + ";; esac\n",
    encoding="utf-8")
(bindir / "nix").chmod(0o755)
os.environ["PATH"] = f"{bindir}:{os.environ['PATH']}"

from nico import config_manager, generator, selfupdate
from nico.server import create_app

selfupdate.running_store_path = lambda here=None: STORE
data = config_manager.get_defaults()
data["_flake_mode"] = False
(cfg / "configuration.nix").write_text(generator.generate_configuration_nix(data), encoding="utf-8")
DE = json.loads((ROOT / "nico" / "static" / "lang" / "de.json").read_text(encoding="utf-8"))

from selenium import webdriver
from selenium.webdriver.chrome.service import Service
import uiwait

PORT = int(os.environ.get("NICO_UI_PORT", 8863))  # run_all.py gives each test its own
app = create_app()
threading.Thread(target=lambda: app.run(port=PORT, threaded=True), daemon=True).start()
uiwait.wait_port(PORT)
opts = webdriver.ChromeOptions()
for f in ("--headless=new", "--no-sandbox", "--disable-dev-shm-usage", "--window-size=1600,1200"):
    opts.add_argument(f)
opts.binary_location = os.environ["CHROME_BIN"]
d = webdriver.Chrome(service=Service(os.environ["CHROMEDRIVER"]), options=opts)
uiwait.install(d)

fails = []
def check(label, cond, got=None):
    print(("  OK   " if cond else "  FAIL ") + label + ("" if cond or got is None else f"  (war: {got})"))
    if not cond: fails.append(label)

def dialog():
    return d.execute_script("""
      const o = [...document.querySelectorAll('.overlay')].find(e => e.querySelector('[data-nd="ok"]'));
      return o ? {text: o.innerText, ok: o.querySelector('[data-nd="ok"]').textContent} : null;""")

try:
    print("1. Aufruf aus dem Tray")
    d.get(f"http://127.0.0.1:{PORT}/?do=selfupdate")
    dl = None
    for _ in range(40):
        time.sleep(0.25)
        dl = dialog()
        if dl:
            break
    check("Frage des Hilfe-Menüs", dl is not None and "github:DSpayreR6/nico" in dl["text"]
          and dl["ok"] == DE["header.helpUpdate"], dl)

    print("\n2. Adresse")
    check("wieder schlicht", d.execute_script("return location.search;") == "",
          d.execute_script("return location.href;"))

    print("\n3. Abbrechen")
    d.execute_script("""[...document.querySelectorAll('.overlay')].find(e => e.querySelector('[data-nd="ok"]'))
                        .querySelector('[data-nd="cancel"]').click();""")
    uiwait.after(d, 1.5)
    check("kein Update gestartet", not (bindir / "calls").exists())

    print("\n4. Ohne ?do=…")
    d.get(f"http://127.0.0.1:{PORT}/")
    uiwait.settle(d, 4)
    check("keine Frage", dialog() is None, dialog())
finally:
    d.quit()

print()
if fails:
    print(f"{len(fails)} FEHLER")
    sys.exit(1)
print("Alle Prüfungen bestanden.")
