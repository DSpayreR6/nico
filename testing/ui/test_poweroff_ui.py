"""Browser-Test: „Nach dem Rebuild herunterfahren“ im Rebuild-Fenster
(manifest N5b, Martin 2026-12-21).

  1. Laufender Rebuild → Schalter sichtbar, Text und ⓘ aus der Sprachdatei
  2. Einschalten → der Job trägt den Wunsch (auch NiCo Tray sieht ihn)
  3. Rebuild fertig → Herunterfahren angefragt (Attrappe), Meldung im
     Fenster, Schalter weg
  4. Fehlgeschlagener Rebuild mit Wunsch → kein Herunterfahren, Meldung

Der Rebuild ist ein Job mit Attrappen-Ausgabe im selben Prozess, das
Herunterfahren eine Attrappe. Eigene Wegwerf-Config. Port 8867.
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
from nico.routes import rebuild
from nico.server import create_app

data = config_manager.get_defaults()
data["_flake_mode"] = False
(cfg / "configuration.nix").write_text(generator.generate_configuration_nix(data), encoding="utf-8")

asked = []
rebuild._poweroff.power_off = lambda: asked.append(1) or None
class NoInh:
    held = False
    def acquire(self, why): return True
    def release(self): pass
rebuild._inhibitor = NoInh()

from selenium import webdriver
from selenium.webdriver.chrome.service import Service

PORT = 8867
DE = json.loads((ROOT / "nico" / "static" / "lang" / "de.json").read_text(encoding="utf-8"))
app = create_app()
threading.Thread(target=lambda: app.run(port=PORT, threaded=True), daemon=True).start()
time.sleep(2)
opts = webdriver.ChromeOptions()
for f in ("--headless=new", "--no-sandbox", "--disable-dev-shm-usage", "--window-size=1600,1200"):
    opts.add_argument(f)
opts.binary_location = os.environ["CHROME_BIN"]
d = webdriver.Chrome(service=Service(os.environ["CHROMEDRIVER"]), options=opts)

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

def row_shown():
    return js("const e = document.getElementById('rebuild-poweroff-row'); return !!e && !e.classList.contains('hidden');")

def start_job(success):
    gate = threading.Event()
    def gen():
        yield 'data: {"type": "output", "line": "building …"}\n\n'
        gate.wait(30)
        yield f'data: {{"type": "done", "success": {"true" if success else "false"}}}\n\n'
    rebuild._start_job(gen, mode="switch", hostname="h")
    return gate

def note():
    return js("return document.getElementById('rebuild-poweroff-note')?.textContent || '';")

try:
    gate = start_job(True)
    d.get(f"http://127.0.0.1:{PORT}/")
    time.sleep(5)

    print("1. Laufender Rebuild")
    check("Rebuild-Fenster offen", js("return !document.getElementById('rebuild-overlay').classList.contains('hidden');"))
    check("Schalter sichtbar", wait(row_shown, 5))
    check("Text aus der Sprachdatei", js(
        "return document.querySelector('#rebuild-poweroff-row [data-i18n]').textContent;") == DE["poweroff.after"])
    check("ⓘ vorhanden", js("return !!document.querySelector('#rebuild-poweroff-row .info-tip');"))
    check("aus", not js("return document.getElementById('rebuild-poweroff-toggle').checked;"))

    print("\n2. Einschalten")
    js("""const el = document.getElementById('rebuild-poweroff-toggle');
          el.checked = true; el.dispatchEvent(new Event('change', {bubbles: true}));""")
    check("Job trägt den Wunsch", wait(lambda: rebuild._job.get("poweroff_after") is True, 3))

    print("\n3. Rebuild fertig")
    gate.set()
    check("Herunterfahren angefragt", wait(lambda: asked == [1], 5), asked)
    check("Meldung im Fenster", wait(lambda: note() == DE["poweroff.started"], 5), note())
    check("Schalter weg", not row_shown())

    print("\n4. Fehlgeschlagen, mit Wunsch")
    js("document.getElementById('rebuild-close-btn').click();")
    time.sleep(0.5)
    asked.clear()
    gate = start_job(False)
    js("attachRebuildMonitor(0);")
    check("Schalter sichtbar", wait(row_shown, 5))
    js("""const el = document.getElementById('rebuild-poweroff-toggle');
          el.checked = true; el.dispatchEvent(new Event('change', {bubbles: true}));""")
    wait(lambda: rebuild._job.get("poweroff_after") is True, 3)
    gate.set()
    check("Meldung: nicht heruntergefahren", wait(lambda: note() == DE["poweroff.failedBuild"], 5), note())
    check("kein Herunterfahren", asked == [], asked)
finally:
    d.quit()

print()
if fails:
    print(f"{len(fails)} FEHLER"); sys.exit(1)
print("ALLE PRÜFUNGEN BESTANDEN")
