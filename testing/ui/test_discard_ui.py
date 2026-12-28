"""Browser-Test: Ungespeicherte Änderungen verwerfen (Knopf neben der Diskette).

Martin, 2026-12-25: gezielt verwerfen ging nicht – einziger Umweg war
Neuladen mit dem Browser-Dialog „Seite verlassen?“. „Datei neu laden“ im
Werkzeug-Menü verwarf zwar, aber ohne Rückfrage, und ließ beim flake.nix-
Formular den roten Punkt stehen. Jetzt ein Knopf neben der Diskette, nur
anklickbar mit Ungespeichertem, Rückfrage im NiCo-Fenster (wie F7 in NiCo
Terminal), dann der gespeicherte Stand.

Geprüft:
  1. ohne Änderung: Knopf sichtbar, aber gesperrt
  2. Panel (configuration.nix): Abbrechen lässt die Änderung, Verwerfen holt
     den alten Wert, roter Punkt weg, Datei unverändert
  3. Textmodus: dasselbe mit dem Text
  4. flake.nix-Formular: Verwerfen, Punkt weg
  5. „Datei neu laden“ mit Ungespeichertem fragt erst

Die Wegwerf-Config und XDG_CONFIG_HOME legt der Test selbst an.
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
data.update({"_flake_mode": True, "flakes": True, "hostname": "h1", "timezone": "Europe/Berlin",
             "flake_hosts": [{"name": "h1"}], "flake_description": "alt-beschreibung"})
(cfg / "configuration.nix").write_text(generator.generate_configuration_nix(data), encoding="utf-8")
(cfg / "flake.nix").write_text(generator.generate_flake_nix(data, nixos_dir=str(cfg)), encoding="utf-8")
(cfg / "hosts" / "h1").mkdir(parents=True)
(cfg / "hosts" / "h1" / "default.nix").write_text(
    generator.generate_host_nix({"hostname": "h1"}, "h1"), encoding="utf-8")
(cfg / "notiz.nix").write_text("{ ... }: {\n  # alt\n}\n", encoding="utf-8")
CO, FL, NOTE = (cfg / n for n in ("configuration.nix", "flake.nix", "notiz.nix"))
DE = json.loads((ROOT / "nico" / "static" / "lang" / "de.json").read_text(encoding="utf-8"))

from selenium import webdriver
from selenium.webdriver.chrome.service import Service
import uiwait
from selenium.webdriver.common.keys import Keys

PORT = int(os.environ.get("NICO_UI_PORT", 8862))  # run_all.py gives each test its own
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

def state():
    return d.execute_script("""
      const b = document.getElementById('discard-tab-btn');
      const s = document.getElementById('save-tab-btn');
      return {exists: !!b, visible: !!b && !b.classList.contains('hidden'),
              enabled: !!b && !b.disabled, dot: !!s && s.classList.contains('unsaved'),
              unsaved: Sidebar.hasUnsaved()};""")

def open_file(rel):
    d.execute_script("Sidebar.selectFile(arguments[0], arguments[0].split('/').pop(), {force: true});", rel)
    uiwait.after(d, 2.5)

def type_into(el_id, value, event="input"):
    d.execute_script("""
      const el = document.getElementById(arguments[0]);
      el.value = arguments[1];
      el.dispatchEvent(new Event('input', {bubbles: true}));
      el.dispatchEvent(new Event('change', {bubbles: true}));""", el_id, value)
    time.sleep(0.5)

def dialog():
    """Title and text of NiCo's dialog, or None."""
    return d.execute_script("""
      const o = [...document.querySelectorAll('.overlay')].find(e => e.querySelector('[data-nd="ok"]'));
      if (!o) return null;
      return {title: o.querySelector('.dialog-title')?.textContent || '', text: o.innerText,
              ok: o.querySelector('[data-nd="ok"]').textContent};""")

def answer(which):
    d.execute_script("""
      const o = [...document.querySelectorAll('.overlay')].find(e => e.querySelector('[data-nd="ok"]'));
      o.querySelector('[data-nd="' + arguments[0] + '"]').click();""", which)
    uiwait.after(d, 2)

def click_discard():
    d.execute_script("document.getElementById('discard-tab-btn').click();")
    time.sleep(0.6)

def value(el_id):
    return d.execute_script("return document.getElementById(arguments[0]).value;", el_id)

try:
    d.get(f"http://127.0.0.1:{PORT}/")
    uiwait.settle(d, 4)

    print("1. Ohne Änderung")
    open_file("configuration.nix")
    st = state()
    check("Knopf da und sichtbar", st["exists"] and st["visible"], st)
    check("… gesperrt", not st["enabled"], st)

    print("\n2. Panel")
    before = CO.read_text(encoding="utf-8")
    type_into("timezone", "Europe/Lisbon")
    st = state()
    check("geändert: Knopf anklickbar", st["enabled"] and st["dot"], st)
    click_discard()
    dl = dialog()
    check("Rückfrage im NiCo-Fenster mit Titel und Datei",
          dl is not None and dl["title"] == DE["term.discardTitle"] and "configuration.nix" in dl["text"]
          and dl["ok"] == DE["term.keyDiscard"], dl)
    answer("cancel")
    check("Abbrechen: Änderung bleibt", value("timezone") == "Europe/Lisbon" and state()["dot"], state())
    click_discard()
    answer("ok")
    st = state()
    check("Verwerfen: alter Wert", value("timezone") == "Europe/Berlin", value("timezone"))
    check("… kein roter Punkt, Knopf gesperrt", not st["dot"] and not st["enabled"], st)
    check("… Datei unverändert", CO.read_text(encoding="utf-8") == before)

    print("\n3. Textmodus")
    open_file("notiz.nix")
    ta = d.find_element("id", "raw-file-editor")
    ta.send_keys(Keys.CONTROL, Keys.END)
    ta.send_keys("\n# neu")
    time.sleep(0.5)
    check("geändert: Knopf anklickbar", state()["enabled"], state())
    click_discard()
    answer("cancel")
    check("Abbrechen: Text bleibt", "# neu" in value("raw-file-editor"))
    click_discard()
    answer("ok")
    check("Verwerfen: alter Text", "# neu" not in value("raw-file-editor")
          and "# alt" in value("raw-file-editor"), value("raw-file-editor"))
    st = state()
    check("… sauber", not st["dot"] and not st["enabled"] and not st["unsaved"], st)
    check("… Datei unverändert", "# neu" not in NOTE.read_text(encoding="utf-8"))

    print("\n4. flake.nix-Formular")
    open_file("flake.nix")
    fl_before = FL.read_text(encoding="utf-8")
    type_into("flake_description", "neu-beschreibung")
    check("geändert: Knopf anklickbar", state()["enabled"] and state()["dot"], state())
    click_discard()
    answer("ok")
    st = state()
    check("Verwerfen: alter Wert", value("flake_description") == "alt-beschreibung",
          value("flake_description"))
    check("… roter Punkt weg", not st["dot"] and not st["unsaved"], st)
    check("… Datei unverändert", FL.read_text(encoding="utf-8") == fl_before)

    print("\n5. Werkzeuge → Datei neu laden mit Ungespeichertem")
    open_file("configuration.nix")
    type_into("timezone", "Europe/Oslo")
    d.execute_script("document.getElementById('tool-reload').click();")
    time.sleep(0.6)
    check("fragt erst", dialog() is not None, dialog())
    answer("cancel")
    check("Abbrechen: Änderung bleibt", value("timezone") == "Europe/Oslo")
    d.execute_script("document.getElementById('tool-reload').click();")
    time.sleep(0.6)
    answer("ok")
    check("bestätigt: alter Wert, sauber", value("timezone") == "Europe/Berlin" and not state()["dot"],
          (value("timezone"), state()))
finally:
    d.quit()

print()
if fails:
    print(f"{len(fails)} FEHLER")
    sys.exit(1)
print("Alle Prüfungen bestanden.")
