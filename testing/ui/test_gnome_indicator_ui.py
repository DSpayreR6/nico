"""Browser-Test: GNOME-Hinweis „AppIndicator hinzufügen“ im Desktop-Abschnitt
(manifest N5, Martin 2026-12-21).

  1. GNOME ohne Updates vom Remote-Repository → kein Hinweis
  2. Updates an → Hinweis mit Text aus der Sprachdatei, ⓘ, Knopf
  3. Klick → Paket gnomeExtensions.appindicator in der Programmliste,
     Text „Hinzugefügt …“, Knopf weg
  4. Speichern → Paket in environment.systemPackages; neu laden → kein Hinweis
  5. Paket entfernen → Hinweis wieder da; KDE → weg; „Mehrere …“ mit GNOME → da

Die Wegwerf-Config legt der Test selbst an. Port 8865.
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
data["desktop_environment"] = "gnome"
(cfg / "configuration.nix").write_text(generator.generate_configuration_nix(data), encoding="utf-8")

from selenium import webdriver
from selenium.webdriver.chrome.service import Service
import uiwait

PORT = int(os.environ.get("NICO_UI_PORT", 8865))  # run_all.py gives each test its own
PKG = "gnomeExtensions.appindicator"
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

def open_sections():
    js("""for (const n of ['DESK', 'NIXS', 'PROG']) {
            const s = document.querySelector(`section[data-section="${n}"]`);
            if (s && s.classList.contains('collapsed')) s.querySelector('.sec-toggle').click();
          }""")
    time.sleep(0.4)

def shown():
    return js("const e = document.getElementById('gnome-indicator-hint');"
              "return !!e && !e.classList.contains('hidden');")

def text():
    return js("return document.getElementById('gnome-indicator-text').textContent;")

def listed():
    return js("return [...document.querySelectorAll('#packages-list .pkg-item')]"
              ".some(e => e.dataset.attr === arguments[0]);", PKG)

def set_toggle(el_id, on):
    js("""const el = document.getElementById(arguments[0]);
          if (el.checked !== arguments[1]) {
            el.checked = arguments[1];
            el.dispatchEvent(new Event('change', {bubbles: true}));
          }""", el_id, on)
    time.sleep(0.6)

def set_desktop(val):
    js("""const s = document.getElementById('desktop_environment');
          s.value = arguments[0]; s.dispatchEvent(new Event('change', {bubbles: true}));""", val)
    time.sleep(0.4)

def save():
    js("document.getElementById('save-tab-btn').click();")
    uiwait.after(d, 2.5)
    return (cfg / "configuration.nix").read_text(encoding="utf-8")

try:
    d.get(f"http://127.0.0.1:{PORT}/")
    uiwait.settle(d, 4)
    open_sections()

    print("1. GNOME, Updates aus")
    check("Desktop GNOME geladen", js("return document.getElementById('desktop_environment').value;") == "gnome")
    check("kein Hinweis", not shown())

    print("\n2. Updates an")
    set_toggle("auto_upgrade", True)
    check("Hinweis sichtbar", shown())
    check("Text aus der Sprachdatei", text() == DE["field.gnomeIndicatorHint"], text())
    check("ⓘ vorhanden", js("return !!document.querySelector('#gnome-indicator-hint .info-tip');"))
    check("Knopf beschriftet", js("return document.getElementById('gnome-indicator-btn').textContent;")
          == DE["field.gnomeIndicatorBtn"])

    print("\n3. Klick")
    js("document.getElementById('gnome-indicator-btn').click();")
    time.sleep(0.6)
    check("Paket in der Liste", listed())
    check("Text „Hinzugefügt …“", shown() and text() == DE["field.gnomeIndicatorAdded"], text())
    check("Knopf verborgen", js("return document.getElementById('gnome-indicator-btn').classList.contains('hidden');"))

    print("\n4. Speichern, neu laden")
    nix = save()
    check("Paket in systemPackages", f"    {PKG}\n" in nix, nix[-800:])
    d.refresh()
    time.sleep(4)
    open_sections()
    check("Paket geladen", listed())
    check("kein Hinweis mehr", not shown())

    print("\n5. Entfernen, Desktop wechseln")
    js("""[...document.querySelectorAll('#packages-list .pkg-item')]
            .find(e => e.dataset.attr === arguments[0]).querySelector('.pkg-delete').click();""", PKG)
    time.sleep(0.4)
    check("Hinweis wieder da", shown() and text() == DE["field.gnomeIndicatorHint"], text())
    set_desktop("kde")
    check("KDE: kein Hinweis", not shown())
    set_desktop("multi")
    js("""document.querySelectorAll('.de-check').forEach(cb => { cb.checked = cb.value === 'gnome' || cb.value === 'kde'; });
          document.getElementById('desktop-multi-list').dispatchEvent(new Event('change', {bubbles: true}));""")
    time.sleep(0.4)
    check("Mehrere mit GNOME: Hinweis", shown())
    set_toggle("auto_upgrade", False)
    check("Updates aus: kein Hinweis", not shown())
finally:
    d.quit()

print()
if fails:
    print(f"{len(fails)} FEHLER"); sys.exit(1)
print("ALLE PRÜFUNGEN BESTANDEN")
