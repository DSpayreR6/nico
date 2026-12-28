"""Browser-Test: Schriftarten ohne Häkchen gehen nicht verloren (2026-12-26).

Der Parser legt jede Schriftart aus fonts.packages in eine Liste („fonts“).
Das Formular übernahm daraus nur die mit Häkchen; eine unter „Weitere“
eingetragene (z. B. cascadia-code) stand danach nirgends, und das nächste
Speichern nahm sie aus der Datei. Gefunden beim Kapitel Schriftarten von
NiCo Terminal. Geprüft:
  1. die eingelesene Datei: Fira Code angehakt, cascadia-code unter „Weitere“
  2. getFormData() schickt beide wieder
  3. die Vorschau (dasselbe wie Speichern) enthält beide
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
data.update(fonts=["fira-code"], fonts_extra="cascadia-code")
(cfg / "configuration.nix").write_text(generator.generate_configuration_nix(data), encoding="utf-8")
assert "cascadia-code" in (cfg / "configuration.nix").read_text(encoding="utf-8")

from selenium import webdriver
from selenium.webdriver.chrome.service import Service
import uiwait

PORT = int(os.environ.get("NICO_UI_PORT", 8874))  # run_all.py gives each test its own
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

try:
    d.get(f"http://127.0.0.1:{PORT}/")
    wait(lambda: d.execute_script("return typeof getFormData === 'function' && _coFormReady"))
    uiwait.after(d, 1)
    parsed = d.execute_script("return fetch('/api/parse/co?path=configuration.nix').then(r => r.json());")
    d.execute_script("clearCoForm(); populateFormFromData(arguments[0]);", parsed)

    print("1. Eingelesen")
    check("Fira Code angehakt",
          d.execute_script("return document.querySelector('.font-check[value=\"fira-code\"]').checked"))
    extra = d.execute_script("return document.getElementById('fonts_extra').value")
    check("cascadia-code unter „Weitere“", extra.strip() == "cascadia-code", extra)

    print("\n2. getFormData")
    form = d.execute_script("return getFormData();")
    check("schickt beide", form["fonts"] == ["fira-code"] and "cascadia-code" in form["fonts_extra"],
          (form["fonts"], form["fonts_extra"]))

    print("\n3. Vorschau")
    code = d.execute_script("""return csrfFetch('/api/preview', {method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({...getFormData(), _path: 'configuration.nix'})})
        .then(r => r.json()).then(j => j.configuration_nix);""")
    check("beide Schriftarten in der Datei", "fira-code" in code and "cascadia-code" in code,
          [l for l in code.splitlines() if "font" in l.lower()][:6])

    errs = [e["message"] for e in d.get_log("browser") if e["level"] == "SEVERE"]
    check("keine JavaScript-Fehler", not errs, errs[:3])
finally:
    d.quit()

print("\n" + ("ALLE PRÜFUNGEN BESTANDEN" if not fails else f"FEHLGESCHLAGEN: {len(fails)}"))
os._exit(1 if fails else 0)
