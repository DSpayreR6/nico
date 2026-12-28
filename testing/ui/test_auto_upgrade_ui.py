"""Browser-Test: Updates vom Remote-Repository im Panel (manifest 0.31.0, Teil 2a).

  1. Nix & System: Schalter aus → Unteroptionen verborgen
  2. Schalter an → Art (Standard boot) und „Ohne Passwort starten“ (an)
     erscheinen, dazu der Hinweis, was auf diesem Rechner fehlt – mit dem
     Weg zum Symlink in den Wörtern der Sprachdatei
  3. Speichern schreibt system.autoUpgrade, Timer-Sperre, nico-activate und
     die Regeldatei; switch ohne Passwort-Schalter lässt beide weg
  4. Neu laden: die Werte stehen wieder im Formular

Die Wegwerf-Config legt der Test selbst an. Port 8864.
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

data = config_manager.get_defaults()
data["_flake_mode"] = False
(cfg / "configuration.nix").write_text(generator.generate_configuration_nix(data), encoding="utf-8")

from selenium import webdriver
from selenium.webdriver.chrome.service import Service
import uiwait

PORT = int(os.environ.get("NICO_UI_PORT", 8864))  # run_all.py gives each test its own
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

def visible(el_id):
    return js("const e = document.getElementById(arguments[0]); return !!e && e.offsetParent !== null;", el_id)

def click_toggle(el_id):
    js("""const el = document.getElementById(arguments[0]);
          el.checked = !el.checked;
          el.dispatchEvent(new Event('change', {bubbles: true}));""", el_id)
    time.sleep(0.8)

def save():
    js("document.getElementById('save-tab-btn').click();")
    uiwait.after(d, 2.5)
    return (cfg / "configuration.nix").read_text(encoding="utf-8")

def open_nixs():
    js("""const s = document.querySelector('section[data-section="NIXS"]');
          if (s && s.classList.contains('collapsed')) s.querySelector('.sec-toggle').click();""")
    time.sleep(0.4)

try:
    d.get(f"http://127.0.0.1:{PORT}/")
    uiwait.settle(d, 4)
    open_nixs()

    print("1. Schalter aus")
    check("Schalter sichtbar", visible("auto_upgrade") or js(
        "return !!document.querySelector('label[for=auto_upgrade]')?.offsetParent;"))
    check("Beschriftung aus der Sprachdatei", js(
        "return document.querySelector('label[for=auto_upgrade] [data-i18n]').textContent;")
        == DE["field.autoUpgrade"])
    check("Unteroptionen verborgen", not visible("auto-upgrade-options"))

    print("\n2. Schalter an")
    click_toggle("auto_upgrade")
    check("Unteroptionen sichtbar", visible("auto-upgrade-options"))
    check("Art: boot", js("return document.getElementById('auto_upgrade_operation').value;") == "boot")
    check("Ohne Passwort: an", js("return document.getElementById('auto_upgrade_nopass').checked;"))
    uiwait.after(d, 1)
    hint = js("return document.getElementById('auto-upgrade-missing').textContent;")
    path = f"{DE['admin.title']} → {DE['admin.settings.rubrikGeneral']} → {DE['admin.adm.symlinkLabel']}"
    check("Hinweis /etc/nixos mit Weg", visible("auto-upgrade-missing") and path in hint, hint)
    check("Hinweis Versionierung", DE["autoUpgrade.needRemote"] in hint, hint)
    check("ⓘ am Schalter", js("return !!document.querySelector('label[for=auto_upgrade] .info-tip');"))

    print("\n3. Speichern")
    text = save()
    check("system.autoUpgrade boot", 'operation = "boot";' in text, text[-1200:])
    check("Timer gesperrt", "systemd.timers.nixos-upgrade.enable = false;" in text)
    check("nico-activate", "systemd.services.nico-activate" in text)
    check("Regeldatei", "50-nico-upgrade.rules" in text)
    js("""const s = document.getElementById('auto_upgrade_operation');
          s.value = 'switch'; s.dispatchEvent(new Event('change', {bubbles: true}));""")
    click_toggle("auto_upgrade_nopass")
    text = save()
    check("switch", 'operation = "switch";' in text, text[-1200:])
    check("switch: kein nico-activate", "nico-activate" not in text)
    check("ohne Passwort-Schalter: keine Regel", "polkit" not in text)

    print("\n4. Neu laden")
    d.refresh()
    time.sleep(4)
    open_nixs()
    check("Schalter an", js("return document.getElementById('auto_upgrade').checked;"))
    check("Art switch", js("return document.getElementById('auto_upgrade_operation').value;") == "switch")
    check("Passwort-Schalter aus", not js("return document.getElementById('auto_upgrade_nopass').checked;"))
    check("Unteroptionen sichtbar", visible("auto-upgrade-options"))
    if os.environ.get("SHOT"):
        js("document.getElementById('auto-upgrade-options').scrollIntoView({block: 'center'});")
        time.sleep(0.5)
        d.save_screenshot(os.environ["SHOT"])
finally:
    d.quit()

print()
if fails:
    print(f"{len(fails)} FEHLER"); sys.exit(1)
print("ALLE PRÜFUNGEN BESTANDEN")
