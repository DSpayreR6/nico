"""Browser-Test: das leere Panel-Formular gleicht config_manager.EMPTY_FORM.

Seit 2026-12-26 füllt /api/parse/co fehlende Felder mit EMPTY_FORM auf,
damit seine Antwort unverändert zurückgeschickt dieselbe Datei ergibt (für
NiCo Terminal; test_parse_co_roundtrip.py). Die Werte sind die des
Web-Formulars nach clearCoForm(), wie getFormData() sie schickt. Ändert
jemand das Formular – neues Feld, anderer Leer-Wert –, muss EMPTY_FORM
mitziehen; dieser Test merkt es:
  1. getFormData() nach clearCoForm() hat genau die Felder von EMPTY_FORM
     (außer den Steuerfeldern mit _)
  2. jeder Wert gleicht dem in EMPTY_FORM
  3. eine geladene Datei füllt das Formular so, dass getFormData() für
     jedes Feld den Wert aus parse/co schickt, den das Formular darstellen
     kann (Gegenprobe: parse/co und Formular sprechen dieselbe Sprache)
Selbstversorgend: legt Config und Einstellungen selbst an.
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
     "git_status_only": False}), encoding="utf-8")
(cfg / "config.json").write_text(json.dumps({"hosts_dir": "hosts"}), encoding="utf-8")

from nico import config_manager, generator
from nico.server import create_app
data = config_manager.get_defaults(); data["_flake_mode"] = False
(cfg / "configuration.nix").write_text(generator.generate_configuration_nix(data), encoding="utf-8")

from selenium import webdriver
from selenium.webdriver.chrome.service import Service
import uiwait

PORT = int(os.environ.get("NICO_UI_PORT", 8873))  # run_all.py gives each test its own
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

def wait(fn, secs=10):
    end = time.time() + secs
    while time.time() < end:
        try:
            if fn():
                return True
        except Exception:
            pass
        time.sleep(0.2)
    return False

EMPTY = config_manager.EMPTY_FORM
try:
    d.get(f"http://127.0.0.1:{PORT}/")
    wait(lambda: d.execute_script("return typeof getFormData === 'function' && _coFormReady"))
    uiwait.after(d, 1)

    print("1. Felder des leeren Formulars")
    form = d.execute_script("clearCoForm(); return getFormData();")
    form = {k: v for k, v in form.items() if not k.startswith("_")}
    check("dieselben Felder wie EMPTY_FORM", set(form) == set(EMPTY),
          {"nur im Formular": sorted(set(form) - set(EMPTY)),
           "nur in EMPTY_FORM": sorted(set(EMPTY) - set(form))})

    print("\n2. Werte")
    differ = {k: (form[k], EMPTY[k]) for k in set(form) & set(EMPTY) if form[k] != EMPTY[k]}
    check("jeder Leer-Wert gleicht EMPTY_FORM", not differ, differ)

    print("\n3. parse/co und Formular")
    parsed = d.execute_script("""return fetch('/api/parse/co?path=configuration.nix')
        .then(r => r.json());""")
    filled = d.execute_script("""clearCoForm(); populateFormFromData(arguments[0]);
        return getFormData();""", parsed)
    off = {k: (filled[k], parsed[k]) for k in EMPTY
           if k in filled and k in parsed and filled[k] != parsed[k]}
    check("Formular schickt zurück, was parse/co geliefert hat", not off,
          dict(list(off.items())[:6]))

    errs = [e["message"] for e in d.get_log("browser") if e["level"] == "SEVERE"]
    check("keine JavaScript-Fehler", not errs, errs[:3])
finally:
    d.quit()

print("\n" + ("ALLE PRÜFUNGEN BESTANDEN" if not fails else f"FEHLGESCHLAGEN: {len(fails)}"))
os._exit(1 if fails else 0)
