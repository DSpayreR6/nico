"""Browser-Test: „Überspringen“ der Vorab-Analyse gibt die Sperre frei.

Martin, 2026-11-29: Rebuild geklickt, Vorab-Analyse lief, „Überspringen“ –
kein Rebuild-Fenster, nur „Rebuild läuft bereits“. Das Fenster schloss sich,
der Dry-Build lief unsichtbar weiter und hielt die Sperre.
Geprüft:
  1. „Überspringen“: der Dry-Build endet sofort, die Sperre ist frei, ein
     Rebuild ließe sich reservieren
  2. Seite verlassen während der Analyse: ebenso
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
(cfg / "configuration.nix").write_text("{ ... }: { }\n", encoding="utf-8")

from nico import prebuild
from nico.routes import rebuild as rb
from nico.server import create_app

# A dry build that would take a minute, with a child like nixos-rebuild → nix.
pidfile = cfg / "child.pid"
prebuild.dry_build_cmd = lambda *a, **k: ["sh", "-c", f"sleep 60 & echo $! > {pidfile}; wait"]

from selenium import webdriver
from selenium.webdriver.chrome.service import Service
import uiwait

PORT = int(os.environ.get("NICO_UI_PORT", 8833))  # run_all.py gives each test its own
app = create_app()
threading.Thread(target=lambda: app.run(port=PORT, threaded=True), daemon=True).start()
uiwait.wait_port(PORT)
opts = webdriver.ChromeOptions()
for f in ("--headless=new", "--no-sandbox", "--disable-dev-shm-usage", "--window-size=1400,900"):
    opts.add_argument(f)
opts.binary_location = os.environ["CHROME_BIN"]
d = webdriver.Chrome(service=Service(os.environ["CHROMEDRIVER"]), options=opts)
uiwait.install(d)

fails = []
def check(label, cond, got=None):
    print(("  OK   " if cond else "  FAIL ") + label + ("" if cond or got is None else f"  (war: {got})"))
    if not cond: fails.append(label)

def wait_for(cond, secs=10.0):
    end = time.time() + secs
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.1)
    return False

def alive(pid):
    try:
        os.kill(pid, 0); return True
    except ProcessLookupError:
        return False

def start_precheck():
    pidfile.unlink(missing_ok=True)
    d.execute_script("window._pre = undefined; _rebuildPrecheck('h', {}).then(r => { window._pre = r; });")
    ok = wait_for(lambda: pidfile.exists() and pidfile.read_text().strip())
    return int(pidfile.read_text().strip()) if ok else None

try:
    d.get(f"http://127.0.0.1:{PORT}/"); uiwait.settle(d, 2.5)

    print("1. Überspringen")
    child = start_precheck()
    check("Analyse läuft und hält die Sperre", child and rb._holder == "precheck", rb._holder)
    d.execute_script("document.getElementById('_rpc-skip').click()")
    check("Dry-Build samt Kind beendet", wait_for(lambda: not alive(child)), child)
    check("Sperre frei", wait_for(lambda: rb._holder is None), rb._holder)
    check("Fenster zu, Rebuild ginge weiter",
          wait_for(lambda: d.execute_script("return window._pre !== undefined && !document.getElementById('_rpc-skip')")))
    got = rb.reserve("rebuild")
    check("Rebuild lässt sich reservieren", got is None, got)
    if got is None:
        rb.release()

    print("2. Seite verlassen")
    child = start_precheck()
    check("Analyse läuft", child and rb._holder == "precheck", rb._holder)
    d.get("about:blank")
    check("Dry-Build beendet", wait_for(lambda: not alive(child)), child)
    check("Sperre frei", wait_for(lambda: rb._holder is None), rb._holder)

    print("\n" + ("Alle Prüfungen bestanden." if not fails else f"FEHLGESCHLAGEN: {fails}"))
finally:
    d.quit()
sys.exit(1 if fails else 0)
