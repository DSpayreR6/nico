"""Browser-Test: Rebuild und Dry-Run mit configuration.nix im Textmodus.

VM-Test Martin 2026-12-20: configuration.nix stand beim Laden der Seite im
Textmodus – das Formular wurde nie geladen. _autoSave antwortete darauf
„nicht gespeichert“, und Rebuild wie Flake-Update brachen ohne ein Wort ab
(nur „Datei gespeichert.“ vom Textmodus, das Vorbereitungsfenster blitzte
kurz auf). Seit Juli im Code. Jetzt: kein Formular, nichts darin geändert →
nichts zu speichern, es geht weiter (save.js, _autoSave).

  1. Textmodus, Seite neu geladen: Formular nicht geladen
  2. Rebuild: kommt bis zum Validator (hier: kritischer Fund der Test-Config,
     sein Fenster erscheint) – vorher endete er nach dem Speichern still
  3. Dry-Run: ebenso bis zum Validator-Fenster
  4. „Flake anlegen“ braucht das Formular: sagt es, statt still zu enden

Standard-Profil, Port 8862. Scheitert auf 94b48ee.
"""
import json, os, pathlib, sys, threading, time

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
from nico.server import create_app
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
import uiwait

PORT = int(os.environ.get("NICO_UI_PORT", 8862))  # run_all.py gives each test its own
DE = json.loads((ROOT / "nico" / "static" / "lang" / "de.json").read_text(encoding="utf-8"))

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

def wait(cond, seconds):
    end = time.time() + seconds
    while time.time() < end:
        try:
            if cond():
                return True
        except Exception:
            pass
        time.sleep(0.25)
    return False

def clear_overlays():
    js("document.querySelectorAll('.overlay:not(.hidden)').forEach(o => o.classList.add('hidden'));"
       "document.querySelectorAll('.overlay').forEach(o => { if (!o.id) o.remove(); });")

def validator_shown():
    return js("return !document.getElementById('validation-results-overlay').classList.contains('hidden');")

def log_toasts():
    js("window._toasts = []; const st = showToast;"
       "window.showToast = (m, k) => { window._toasts.push([k, m]); return st(m, k); };")

try:
    d.get(f"http://127.0.0.1:{PORT}/")
    uiwait.settle(d, 4)
    clear_overlays()
    js("Sidebar.selectFile('configuration.nix', 'configuration.nix', {force: true});")
    uiwait.after(d, 2)
    js("document.getElementById('panel-toggle-check').click();")
    uiwait.after(d, 2)
    if js("return !document.getElementById('restructure-overlay').classList.contains('hidden');"):
        js("document.getElementById('restructure-ok-btn').click();")
        uiwait.after(d, 2)

    print("1. Textmodus, Seite neu geladen")
    d.refresh()
    time.sleep(5)
    clear_overlays()
    check("configuration.nix im Textmodus",
          js("return document.getElementById('panel-toggle-btn')?.dataset.mode;") == "r")
    check("Formular nicht geladen", js("return _canSaveCurrentCoForm();") is False)

    print("2. Rebuild")
    log_toasts()
    js("window._rbDone = false; openRebuild('switch').finally(() => { window._rbDone = true; });")
    check("Optionsfenster", wait(lambda: js("return !!document.getElementById('_rbo-ok');"), 10))
    js("document.getElementById('_rbo-ok').click();")
    reached = wait(validator_shown, 20)
    check("kommt bis zum Validator (vorher: stilles Ende nach dem Speichern)", reached,
          js("return [window._rbDone, window._toasts];"))
    check("keine Fehlermeldung", not any(k == "error" for k, _m in js("return window._toasts;")),
          js("return window._toasts;"))
    clear_overlays()
    wait(lambda: js("return window._rbDone;"), 10)

    print("3. Dry-Run")
    log_toasts()
    js("runDryRun();")
    check("kommt bis zum Validator", wait(validator_shown, 20), js("return window._toasts;"))
    clear_overlays()
    time.sleep(1)

    print("4. Flake anlegen braucht das Formular")
    log_toasts()
    js("_confirmFlakeCreate = async () => 'testhost'; window._fl = false;"
       "createFlake().finally(() => { window._fl = true; });")
    wait(lambda: js("return window._fl;"), 10)
    check("sagt, dass das Formular fehlt",
          ["error", DE["errors.ERR_FORM_NOT_LOADED"]] in js("return window._toasts;"),
          js("return window._toasts;"))
finally:
    d.quit()

print()
if fails:
    print(f"{len(fails)} FEHLER"); sys.exit(1)
print("ALLE PRÜFUNGEN BESTANDEN")
