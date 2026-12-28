"""Browser-Test: Ein Schalter zeigt „an“ nur bei gespeichertem true
(Laptop-Test Martin, 2026-12-28).

Fund: „NiCo aktualisieren“ fragte nach der Freigabe, obwohl der Schalter
unter Einstellungen → NiCo → Diesen Rechner lesen auf „an“ stand; einmal
aus- und einschalten half. Die Anzeige wertete jeden Wert außer leer/0 als
„an“ (`!!value`), die Prüfung im Server verlangt genau true
(hostread.allowed, `is True`). Woher der abweichende Wert kam, ist
ungeklärt; jetzt gilt in der Anzeige dieselbe Regel wie im Server.

Geprüft:
  1. read_host_profile = "true" (Text) in settings.json → Schalter aus,
     Server verweigert (403).
  2. read_host_profile = true → Schalter an, Server erlaubt.
  3. Einschalten über den Schalter repariert den Wert (true gespeichert).

Start wie die anderen Browser-Tests (testing/ui/README.md), Profil standard.
"""
import json, os, pathlib, sys, threading, time
ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
from nico.server import create_app
from nico import config_manager, hostread
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
import uiwait

PORT = int(os.environ.get("NICO_UI_PORT", 8882))  # run_all.py gives each test its own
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

def store(value):
    """Write the raw value into settings.json, past save_app_settings."""
    f = config_manager.APP_SETTINGS_FILE
    data = json.loads(f.read_text(encoding="utf-8"))
    data["read_host_profile"] = value
    f.write_text(json.dumps(data, indent=2), encoding="utf-8")

def shown():
    d.execute_script("_loadAdminSettings();"); uiwait.after(d, 1)
    return d.execute_script(
        "return document.querySelector('input[data-setting=\"read_host_profile\"]')?.checked ?? null")

try:
    d.get(f"http://127.0.0.1:{PORT}/"); uiwait.settle(d, 4)

    print("1. Wert \"true\" als Text")
    store("true")
    check("Schalter aus", shown() is False, shown())
    check("Server verweigert", hostread.allowed(hostread.PROFILE) is False)

    print("2. Wert true")
    store(True)
    check("Schalter an", shown() is True, shown())
    check("Server erlaubt", hostread.allowed(hostread.PROFILE) is True)

    print("3. Einschalten repariert")
    store("true")
    shown()
    d.execute_script("""const cb = document.querySelector('input[data-setting="read_host_profile"]');
      cb.checked = true; cb.dispatchEvent(new Event('change', {bubbles: true}));""")
    uiwait.after(d, 1.5)
    raw = json.loads(config_manager.APP_SETTINGS_FILE.read_text(encoding="utf-8")).get("read_host_profile")
    check("true gespeichert", raw is True, raw)
finally:
    d.quit()

print()
if fails:
    print(f"{len(fails)} FEHLER: " + ", ".join(fails))
    sys.exit(1)
print("Alle Prüfungen bestanden.")
