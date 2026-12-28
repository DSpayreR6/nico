"""Browser-Test: Profi-Modus (2026-12-15).

Prüft, was sich nur im echten Browser zeigt:

  * panel_default=x: linke Spalte und Panel-Schalter weg, die #p-Datei
    configuration.nix steht im Texteditor, der Inhaltsbereich ist so breit
    wie das Fenster abzüglich des Dateibaums
  * Syntaxfehler gespeichert: schmale Hinweiszeile über dem Editor mit der
    Zeile, eigener Text (kein „rechts beheben“); repariert: Zeile weg, #p bleibt in der Datei (kein #r gesetzt)
  * Einstellungen: Auswahl steht auf Profi; Umstellen auf Panel zeigt linke
    Spalte und Formular wieder, zurück auf Profi blendet sie aus
  * Importfrage: vier Knöpfe, Textmodus vorgewählt, Erklärung in Zeilen

Legt sich seine Wegwerf-Config selbst an (eigenes XDG_CONFIG_HOME). Aufruf
sonst wie in testing/ui/README.md.
"""
import json, os, pathlib, sys, tempfile, threading, time

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

xdg = pathlib.Path(tempfile.mkdtemp(prefix="nico-xdg-"))
cfg = pathlib.Path(tempfile.mkdtemp(prefix="nico-cfg-"))
os.environ["XDG_CONFIG_HOME"] = str(xdg)
os.environ["XDG_CACHE_HOME"] = str(xdg / "cache")
(xdg / "nico").mkdir(parents=True)
(xdg / "nico" / "settings.json").write_text(
    json.dumps({"nixos_config_dir": str(cfg), "language": "de", "options_asked": True, "git_sync": False}),
    encoding="utf-8")

from nico import config_manager, core, generator          # noqa: E402
from nico.server import create_app                        # noqa: E402
from selenium import webdriver                            # noqa: E402
from selenium.webdriver.common.by import By               # noqa: E402
from selenium.webdriver.chrome.service import Service     # noqa: E402
import uiwait

CONF = cfg / "configuration.nix"
start = config_manager.get_defaults()
start.update({"hostname": "profi-test", "boot_loader": "systemd-boot"})
CONF.write_text(generator.generate_configuration_nix(start), encoding="utf-8")
(cfg / "hardware-configuration.nix").write_text(
    '{ ... }:\n{\n  fileSystems."/" = { device = "/dev/sda1"; fsType = "ext4"; };\n}\n',
    encoding="utf-8")
(cfg / "config.json").write_text(json.dumps({"panel_default": "x"}), encoding="utf-8")

PORT = int(os.environ.get("NICO_UI_PORT", 8859))  # run_all.py gives each test its own
app = create_app()
threading.Thread(target=lambda: app.run(port=PORT, threaded=True), daemon=True).start()
uiwait.wait_port(PORT)

opts = webdriver.ChromeOptions()
for f in ("--headless=new", "--no-sandbox", "--disable-dev-shm-usage", "--window-size=1600,1200"):
    opts.add_argument(f)
opts.binary_location = os.environ["CHROME_BIN"]
d = webdriver.Chrome(service=Service(os.environ["CHROMEDRIVER"]), options=opts)
uiwait.install(d)
d.set_script_timeout(20)

fails = []
def check(label, cond):
    try:
        ok = bool(cond() if callable(cond) else cond)
        note = ""
    except Exception as exc:
        ok, note = False, f"  ({type(exc).__name__}: {exc})"[:160]
    print(("  OK   " if ok else "  FAIL ") + label + note)
    if not ok:
        fails.append(label)

def js(script, *args):
    return d.execute_script(script, *args)

def dismiss_dialogs():
    js("""document.querySelectorAll('.overlay:not(.hidden)').forEach(o => {
            if (o.id) o.classList.add('hidden'); else o.remove(); });""")

def load():
    d.get(f"http://127.0.0.1:{PORT}/")
    uiwait.settle(d, 5)
    dismiss_dialogs()

def shown(selector):
    return js("const e = document.querySelector(arguments[0]); "
              "return !!e && e.getClientRects().length > 0;", selector)

def editor():
    return js("return document.getElementById('raw-file-editor')?.value ?? null;")

def type_editor(text):
    js("""const ta = document.getElementById('raw-file-editor'); ta.value = arguments[0];
          ta.dispatchEvent(new Event('input', {bubbles: true}));""", text)

def save():
    return d.execute_async_script(
        "const cb = arguments[0]; Sidebar.saveActive({ toast: false }).then(cb, () => cb(false));")

disk = lambda: CONF.read_text(encoding="utf-8")

try:
    load()

    print("\n1. Nach dem Laden (Profi)")
    check("body trägt pro-mode", lambda: js("return document.body.classList.contains('pro-mode');"))
    check("linke Spalte weg", lambda: not shown("aside.settings-panel"))
    check("Panel-Schalter weg", lambda: not shown("#panel-toggle"))
    check("configuration.nix (#p) im Texteditor", lambda: "profi-test" in (editor() or ""))
    check("Hinweiszeile verborgen", lambda: not shown("#pro-hint"))
    check("Inhaltsbereich fast so breit wie das Fenster", lambda: js(
        "return document.querySelector('.content-area').getBoundingClientRect().width;")
        > 1600 - 260)

    print("\n2. Syntaxfehler")
    good = editor()
    type_editor(good.replace('networking.hostName', 'networking.hostName = ;\n  x'))
    save()
    time.sleep(2)
    check("Hinweiszeile sichtbar", lambda: shown("#pro-hint"))
    check("Hinweis nennt eine Zeile", lambda: any(ch.isdigit() for ch in
          d.find_element(By.ID, "pro-hint-text").text))
    check("Hinweis ohne „rechts“ und „Nur im Textmodus“", lambda: not any(
          w in d.find_element(By.ID, "pro-hint-text").text for w in ("Rechts", "rechts", "Nur im Textmodus")))
    check("linke Spalte bleibt weg", lambda: not shown("aside.settings-panel"))
    type_editor(good)
    save()
    time.sleep(2)
    check("repariert: Hinweiszeile weg", lambda: not shown("#pro-hint"))
    check("Datei behält #p", lambda: core.get_panel_mode(disk()) == "p")

    print("\n3. Einstellungen")
    js("openAdmin(); _switchAdminTab('einstellungen');")
    uiwait.after(d, 2)
    check("Auswahl steht auf Profi", lambda: js(
        "return document.getElementById('setting-panel-default').value;") == "x")
    js("""const s = document.getElementById('setting-panel-default'); s.value = 'p';
          s.dispatchEvent(new Event('change'));""")
    uiwait.after(d, 4)
    check("config.json: p", lambda: json.loads((cfg / "config.json").read_text())
          .get("panel_default") == "p")
    check("body ohne pro-mode", lambda: not js("return document.body.classList.contains('pro-mode');"))
    js("closeAdmin();")
    uiwait.after(d, 1)
    check("linke Spalte wieder da", lambda: shown("aside.settings-panel"))
    check("Formular sichtbar", lambda: shown("#config-form"))
    check("Panel-Schalter sichtbar", lambda: shown("#panel-toggle"))
    js("openAdmin(); _switchAdminTab('einstellungen');")
    uiwait.after(d, 2)
    js("""const s = document.getElementById('setting-panel-default'); s.value = 'x';
          s.dispatchEvent(new Event('change'));""")
    uiwait.after(d, 4)
    js("closeAdmin();")
    uiwait.after(d, 1)
    check("zurück auf Profi: linke Spalte weg", lambda: not shown("aside.settings-panel"))
    check("zurück auf Profi: Texteditor", lambda: "profi-test" in (editor() or ""))

    print("\n4. Importfrage")
    js("window._askRes = 'pending'; askImportEditMode().then(v => { window._askRes = v; });")
    uiwait.after(d, 1)
    modes = js("return [...document.querySelectorAll('.overlay [data-mode]')].map(b => b.dataset.mode);")
    check("vier Knöpfe untereinander: Panel-Modus, Textmodus / Panel optional, ohne Panel, Abbrechen", lambda: modes == ["p", "r", "x", ""])
    check("Knöpfe untereinander", lambda: js(
        "return getComputedStyle(document.querySelector('.overlay .dialog-actions-stack')).flexDirection;")
        == "column")
    check("Textmodus vorgewählt", lambda: js(
        "return document.querySelector('.overlay [data-mode=\"r\"]').classList.contains('btn-primary');"))
    check("Erklärung in Zeilen", lambda: js(
        "return getComputedStyle(document.querySelector('.overlay .dialog-info')).whiteSpace;")
        == "pre-line")
    js("document.querySelector('.overlay [data-mode=\"x\"]').click();")
    uiwait.after(d, 1)
    check("Profi gewählt → x", lambda: js("return window._askRes;") == "x")
finally:
    d.quit()

print("\n" + ("ALLE PRÜFUNGEN BESTANDEN" if not fails else f"FEHLGESCHLAGEN: {fails}"))
sys.exit(1 if fails else 0)
