"""Browser-Test: zwei Tabs, ein Formular (Martin, 2026-12-06).

Martins Fund in seiner produktiven Config: Tab 1 speicherte, danach
speicherte Tab 2 mit seinem älteren Formular – ohne Rückfrage, Tab 1's
Änderung war weg. Jetzt schickt jeder Tab seine Kennung mit (core.js,
X-NiCo-Tab), und Tab 2 bekommt das Fenster „Datei außerhalb von NiCo
geändert“.

Zwei echte Fenster im selben Browser, beide mit dem Formular von
configuration.nix. Port 8853.
"""
import json, os, pathlib, sys, threading, time

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
from nico.server import create_app
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
import uiwait

PORT = int(os.environ.get("NICO_UI_PORT", 8853))  # run_all.py gives each test its own
settings = json.loads((pathlib.Path(os.environ["XDG_CONFIG_HOME"]) / "nico" / "settings.json")
                      .read_text(encoding="utf-8"))
cfg = pathlib.Path(settings["nixos_config_dir"])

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

def set_host_and_save(name):
    js("const e = document.getElementById('hostname'); e.value = arguments[0];"
       "e.dispatchEvent(new Event('input', {bubbles: true}));"
       "window._saveDone = false; saveConfig().finally(() => { window._saveDone = true; });", name)
    for _ in range(40):
        time.sleep(0.25)
        if js("return window._saveDone === true || "
              "!document.getElementById('outside-overlay').classList.contains('hidden');"):
            break

def clear_overlays():
    js("document.querySelectorAll('.overlay:not(.hidden)').forEach(o => {"
       "  if (o.id !== 'outside-overlay') o.remove(); });")

try:
    d.get(f"http://127.0.0.1:{PORT}/")
    uiwait.settle(d, 4)
    clear_overlays()
    tab_a = d.current_window_handle
    d.switch_to.new_window("tab")
    d.get(f"http://127.0.0.1:{PORT}/")
    uiwait.settle(d, 4)
    clear_overlays()
    tab_b = d.current_window_handle
    ids = [js("return NICO_TAB;")]
    d.switch_to.window(tab_a)
    ids.append(js("return NICO_TAB;"))
    check("jeder Tab hat seine eigene Kennung", ids[0] and ids[1] and ids[0] != ids[1], ids)

    print("1. Tab A speichert")
    set_host_and_save("vontabA")
    check("gespeichert", '"vontabA"' in (cfg / "configuration.nix").read_text(encoding="utf-8"))
    check("keine Rückfrage in Tab A",
          js("return document.getElementById('outside-overlay').classList.contains('hidden');"))

    print("2. Tab B speichert mit älterem Formular")
    d.switch_to.window(tab_b)
    set_host_and_save("vontabB")
    shown = js("return !document.getElementById('outside-overlay').classList.contains('hidden');")
    check("Fenster „außerhalb geändert“ erscheint", shown)
    check("Stand von Tab A bleibt",
          '"vontabA"' in (cfg / "configuration.nix").read_text(encoding="utf-8")
          and '"vontabB"' not in (cfg / "configuration.nix").read_text(encoding="utf-8"))
    if shown:
        js("document.getElementById('outside-reload-btn').click();")
        uiwait.after(d, 1.5)
        check("Neu laden: Tab B zeigt den Stand von Tab A",
              js("return document.getElementById('hostname').value;") == "vontabA",
              js("return document.getElementById('hostname').value;"))

    print("3. Tab A speichert weiter ohne Rückfrage")
    d.switch_to.window(tab_a)
    set_host_and_save("nochmalA")
    check("ohne Rückfrage gespeichert",
          '"nochmalA"' in (cfg / "configuration.nix").read_text(encoding="utf-8")
          and js("return document.getElementById('outside-overlay').classList.contains('hidden');"))
finally:
    d.quit()

print("\n" + ("ALLE PRÜFUNGEN BESTANDEN" if not fails else f"FEHLGESCHLAGEN: {fails}"))
os._exit(1 if fails else 0)
