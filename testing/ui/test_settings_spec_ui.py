"""Browser-Test: Einstellungszeilen aus nico/settings_spec.py.

Stufe A (NiCo Terminal, 2026-12-25): drei Einstellungen stehen als Daten und
die Weboberfläche baut ihre Zeilen daraus; ein allgemeiner Block in admin.js
lädt und speichert sie. Geprüft:
  1. die Zeilen sind da, mit Text, ⓘ und Schalter wie vorher
  2. Farbschema: Auswahl aus /api/themes, Wechsel speichert und lädt neu
     (Verhalten „reload“)
  3. Code ohne Farben: zeigt den gespeicherten Wert, Klick speichert in
     settings.json (Speicherort „machine“)
  4. Nach dem Rebuild hochladen: Prüfung „check_write“ schlägt fehl →
     Schalter bleibt aus, nichts gespeichert; Prüfung erfolgreich →
     gespeichert in config.json (Speicherort „config“)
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
SETTINGS = xdg / "nico" / "settings.json"
SETTINGS.write_text(json.dumps(
    {"nixos_config_dir": str(cfg), "language": "de", "options_asked": True, "git_sync": False,
     "git_status_only": False, "code_view_plain": True, "theme": "catppuccin-mocha"}),
    encoding="utf-8")
CONFIG = cfg / "config.json"
CONFIG.write_text(json.dumps({"hosts_dir": "hosts"}), encoding="utf-8")

from nico import config_manager, generator
from nico.server import create_app
data = config_manager.get_defaults(); data["_flake_mode"] = False
(cfg / "configuration.nix").write_text(generator.generate_configuration_nix(data), encoding="utf-8")

from selenium import webdriver
from selenium.webdriver.chrome.service import Service

PORT = 8847
app = create_app()
threading.Thread(target=lambda: app.run(port=PORT, threaded=True), daemon=True).start()
time.sleep(2)
opts = webdriver.ChromeOptions()
for f in ("--headless=new", "--no-sandbox", "--disable-dev-shm-usage", "--window-size=1400,900"):
    opts.add_argument(f)
opts.binary_location = os.environ["CHROME_BIN"]
d = webdriver.Chrome(service=Service(os.environ["CHROMEDRIVER"]), options=opts)

fails = []
def check(label, cond, got=None):
    print(("  OK   " if cond else "  FAIL ") + label + ("" if cond or got is None else f"  (war: {got})"))
    if not cond: fails.append(label)

def wait(fn, secs=8):
    for _ in range(int(secs / 0.2)):
        v = fn()
        if v:
            return v
        time.sleep(0.2)
    return fn()

def stored(path):
    return json.loads(path.read_text(encoding="utf-8"))

def open_settings():
    d.execute_script("""openAdmin(); _switchAdminTab('einstellungen');
      document.querySelectorAll('.settings-group').forEach(g => g.classList.remove('collapsed'));""")
    time.sleep(1)

try:
    d.get(f"http://127.0.0.1:{PORT}/")
    wait(lambda: d.execute_script("return typeof openAdmin === 'function'"))
    time.sleep(1.5)
    open_settings()

    print("1. Zeilen aus der Beschreibung")
    rows = d.execute_script("""return [...document.querySelectorAll('[data-setting]')].map(el => ({
        key: el.dataset.setting, store: el.dataset.store, tag: el.tagName,
        label: el.closest('label, div').textContent.replace(/\\s+/g, ' ').trim(),
        tip: !!el.closest('label, div').querySelector('.info-tip') }));""")
    by = {r["key"]: r for r in rows}
    check("drei Einträge", sorted(by) == ["code_view_plain", "push_after_rebuild", "theme"], sorted(by))
    check("Farbschema ist eine Auswahl", by.get("theme", {}).get("tag") == "SELECT")
    check("Code ohne Farben hat Text und ⓘ",
          "Vorschau" in by.get("code_view_plain", {}).get("label", "")
          and by.get("code_view_plain", {}).get("tip"), by.get("code_view_plain"))
    check("Hochladen speichert in der Config", by.get("push_after_rebuild", {}).get("store") == "config")

    print("\n2. Farbschema")
    themes = d.execute_script("""return fetch('/api/themes').then(r => r.json())
        .then(l => l.map(t => t.id));""")
    opts_ = wait(lambda: d.execute_script(
        "return [...document.getElementById('setting-theme').options].map(o => o.value)"))
    check("Auswahl = Liste aus /api/themes", opts_ == themes, opts_)
    check("gespeichertes Schema gewählt",
          d.execute_script("return document.getElementById('setting-theme').value") == "catppuccin-mocha")
    other = next(t for t in themes if t != "catppuccin-mocha")
    d.execute_script("window.__vorher = 1;")
    d.execute_script("""const s = document.getElementById('setting-theme');
      s.value = arguments[0]; s.dispatchEvent(new Event('change', {bubbles: true}));""", other)
    check("Wechsel in settings.json", wait(lambda: stored(SETTINGS).get("theme") == other),
          stored(SETTINGS).get("theme"))
    check("Seite lädt neu", wait(lambda: d.execute_script("return window.__vorher === undefined")))
    wait(lambda: d.execute_script("return typeof openAdmin === 'function'"))
    time.sleep(1.5)
    open_settings()

    print("\n3. Code ohne Farben")
    check("zeigt den gespeicherten Wert (an)",
          wait(lambda: d.execute_script("return document.getElementById('setting-code-view-plain').checked")))
    d.execute_script("document.querySelector('label[for=setting-code-view-plain]').click()")
    check("Klick speichert aus in settings.json",
          wait(lambda: stored(SETTINGS).get("code_view_plain") is False),
          stored(SETTINGS).get("code_view_plain"))

    print("\n4. Nach dem Rebuild hochladen")
    d.execute_script("document.getElementById('git-push-settings-row').classList.remove('hidden')")
    d.execute_script("""_SETTING_BEFORE_ON.check_write = async () => false;
      document.querySelector('label[for=setting-push-after-rebuild]').click();""")
    time.sleep(1)
    check("Prüfung fehlgeschlagen: Schalter bleibt aus",
          d.execute_script("return document.getElementById('setting-push-after-rebuild').checked") is False)
    check("Prüfung fehlgeschlagen: nichts gespeichert", "push_after_rebuild" not in stored(CONFIG),
          stored(CONFIG))
    d.execute_script("""_SETTING_BEFORE_ON.check_write = async () => true;
      document.querySelector('label[for=setting-push-after-rebuild]').click();""")
    check("Prüfung erfolgreich: in config.json gespeichert",
          wait(lambda: stored(CONFIG).get("push_after_rebuild") is True), stored(CONFIG))
    check("nicht in settings.json", "push_after_rebuild" not in stored(SETTINGS))

    errs = [e["message"] for e in d.get_log("browser") if e["level"] == "SEVERE"]
    check("keine JavaScript-Fehler", not errs, errs[:3])
finally:
    d.quit()

print("\n" + ("ALLE PRÜFUNGEN BESTANDEN" if not fails else f"FEHLGESCHLAGEN: {len(fails)}"))
sys.exit(1 if fails else 0)
