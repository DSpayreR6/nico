"""Browser-Test: Sektionsfilter nur im Config-Formular (Martin 2026-12-26).

  1. „Genutzte Sektionen“ → leere Sektionen des Config-Formulars weg,
     System bleibt
  2. Die Sektionen des flake.nix-Panels (Allgemein, Inputs, Outputs, Hosts)
     bleiben unberührt – dort gibt es keinen Filterknopf
  3. „Alle Sektionen“ → alles wieder da

Eigene Wegwerf-Config. Port 8879.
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
    {"nixos_config_dir": str(cfg), "language": "de", "options_asked": True, "git_sync": False}),
    encoding="utf-8")
(cfg / "config.json").write_text(json.dumps({"hosts_dir": "hosts"}), encoding="utf-8")

from nico import config_manager, generator
from nico.server import create_app

data = config_manager.get_defaults()
data["_flake_mode"] = False
(cfg / "configuration.nix").write_text(generator.generate_configuration_nix(data), encoding="utf-8")
(cfg / "hardware-configuration.nix").write_text("{ ... }: { }\n", encoding="utf-8")

from selenium import webdriver
from selenium.webdriver.chrome.service import Service
import uiwait

PORT = int(os.environ.get("NICO_UI_PORT", 8879))  # run_all.py gives each test its own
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

def js(code, *args):
    return d.execute_script(code, *args)

HIDDEN = "return [...document.querySelectorAll('{0} section[data-section].sec-hidden')].map(s => s.dataset.section)"

try:
    d.get(f"http://127.0.0.1:{PORT}/")
    uiwait.settle(d, 5)

    print("1. Genutzte Sektionen")
    js("document.querySelector('.sec-filter-option[data-filter=\"non-empty\"]').click();")
    time.sleep(0.5)
    co = js(HIDDEN.format("#config-form"))
    check("leere Sektionen des Formulars weg", len(co) >= 3, co)
    check("System bleibt", "SYST" not in co, co)

    print("\n2. flake.nix-Panel unberührt")
    fl = js(HIDDEN.format("#flake-form"))
    check("keine Flake-Sektion ausgeblendet", fl == [], fl)

    print("\n3. Alle Sektionen")
    js("document.querySelector('.sec-filter-option[data-filter=\"all\"]').click();")
    time.sleep(0.5)
    check("alles wieder da", js(HIDDEN.format("")) == [], js(HIDDEN.format("")))
finally:
    d.quit()

print("\n" + ("ALLE PRÜFUNGEN BESTANDEN" if not fails else f"FEHLGESCHLAGEN: {len(fails)}"))
sys.exit(1 if fails else 0)
