"""Browser-Test: mehrere Desktop-Umgebungen im Abschnitt Desktop (2026-12-15).

Prüft, was sich nur im echten Browser zeigt:

  * eine Umgebung aus der Datei: Auswahl zeigt sie, Liste verborgen
  * „Mehrere …“ blendet die Liste ein, die bisherige Umgebung ist schon
    angehakt, der Anmeldebildschirm ist ihrer
  * KDE dazu: die SSH-Passwortabfrage erscheint; ohne Wahl kein
    askPassword in der Vorschau, mit Wahl KDE die ksshaskpass-Zeile
  * ein von Hand gewählter Anmeldebildschirm bleibt beim Ändern der Liste
  * Speichern schreibt beide Umgebungen und #f4, Neuladen zeigt alles wieder
  * zurück auf eine Umgebung: Liste verborgen, Datei wieder #f2
  * i3 + Sway mit „Keiner“: LightDM ausdrücklich aus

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
start.update({"hostname": "desk-test", "boot_loader": "systemd-boot",
              "desktop_environment": "gnome"})
CONF.write_text(generator.generate_configuration_nix(start), encoding="utf-8")
(cfg / "hardware-configuration.nix").write_text(
    '{ ... }:\n{\n  fileSystems."/" = { device = "/dev/sda1"; fsType = "ext4"; };\n}\n',
    encoding="utf-8")

PORT = int(os.environ.get("NICO_UI_PORT", 8858))  # run_all.py gives each test its own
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

def val(element_id):
    return d.find_element(By.ID, element_id).get_attribute("value")

def hidden(element_id):
    return "hidden" in (d.find_element(By.ID, element_id).get_attribute("class") or "")

def select(element_id, value):
    js("""const s = document.getElementById(arguments[0]); s.value = arguments[1];
          s.dispatchEvent(new Event('change', {bubbles: true}));""", element_id, value)
    uiwait.after(d, 2)            # the preview is debounced

def tick(de, on=True):
    js("""const cb = document.querySelector('.de-check[value="' + arguments[0] + '"]');
          cb.checked = arguments[1];
          cb.dispatchEvent(new Event('change', {bubbles: true}));""", de, on)
    uiwait.after(d, 2)

def ticked():
    return js("return [...document.querySelectorAll('.de-check:checked')].map(c => c.value);")

def preview():
    return js("return document.getElementById('preview-configuration').dataset.sourceCode || '';")

def save():
    return d.execute_async_script("const done = arguments[0]; saveConfig().then(done, () => done(false));")

disk = lambda: CONF.read_text(encoding="utf-8")
ASK = "ksshaskpass"

try:
    load()

    print("\n1. Nach dem Laden: GNOME allein")
    check("Auswahl = GNOME", lambda: val("desktop_environment") == "gnome")
    check("Liste verborgen", lambda: hidden("desktop-multi-detail"))
    check("Datei #f2", lambda: core.get_file_format(disk()) == 2)

    print("\n2. Mehrere …")
    select("desktop_environment", "multi")
    check("Liste sichtbar", lambda: not hidden("desktop-multi-detail"))
    check("GNOME schon angehakt", lambda: ticked() == ["gnome"])
    check("Anmeldebildschirm = GDM", lambda: val("display_manager") == "gdm")
    check("SSH-Abfrage verborgen", lambda: hidden("ssh-askpass-detail"))
    check("ⓘ am Anmeldebildschirm", lambda: js(
        "return document.querySelector('label[for=display_manager] .info-tip').dataset.tip")
        == "field.displayManagerInfo")

    print("\n3. KDE dazu")
    tick("kde")
    check("SSH-Abfrage sichtbar", lambda: not hidden("ssh-askpass-detail"))
    check("Vorgabe „bitte auswählen“", lambda: val("ssh_askpass") == "")
    check("Vorschau: beide Umgebungen", lambda: "plasma6.enable = true" in preview()
          and "gnome.enable = true" in preview())
    check("Vorschau: kein askPassword", lambda: "askPassword" not in preview())
    select("ssh_askpass", "kde")
    check("Vorschau: ksshaskpass", lambda: ASK in preview())

    print("\n4. Anmeldebildschirm von Hand")
    select("display_manager", "sddm")
    tick("cosmic")
    check("SDDM bleibt beim Ändern der Liste", lambda: val("display_manager") == "sddm")
    tick("cosmic", False)
    check("Vorschau: SDDM, kein GDM", lambda: "sddm.enable = true" in preview()
          and "gdm.enable" not in preview())

    print("\n5. Speichern und neu laden")
    check("Speichern meldet Erfolg", lambda: save() is True)
    check("Datei: beide Umgebungen", lambda: "plasma6.enable = true" in disk()
          and "gnome.enable = true" in disk())
    check("Datei: ksshaskpass", lambda: ASK in disk())
    check("Datei #f4", lambda: core.get_file_format(disk()) == 4)
    load()
    check("nach dem Laden: Mehrere", lambda: val("desktop_environment") == "multi")
    check("nach dem Laden: GNOME + KDE angehakt", lambda: ticked() == ["gnome", "kde"])
    check("nach dem Laden: SDDM", lambda: val("display_manager") == "sddm")
    check("nach dem Laden: Abfrage KDE", lambda: val("ssh_askpass") == "kde")
    check("nach dem Laden: Liste und Abfrage sichtbar",
          lambda: not hidden("desktop-multi-detail") and not hidden("ssh-askpass-detail"))

    print("\n6. Zurück auf eine Umgebung")
    select("desktop_environment", "kde")
    check("Liste verborgen", lambda: hidden("desktop-multi-detail"))
    check("Vorschau ohne GNOME und askPassword", lambda: "gnome.enable" not in preview()
          and "askPassword" not in preview())
    check("Speichern", lambda: save() is True)
    check("Datei #f2", lambda: core.get_file_format(disk()) == 2)

    print("\n7. i3 + Sway mit „Keiner“")
    select("desktop_environment", "i3")
    select("desktop_environment", "multi")
    check("i3 schon angehakt", lambda: ticked() == ["i3"])
    tick("sway")
    check("Anmeldebildschirm = Keiner", lambda: val("display_manager") == "")
    check("Vorschau: LightDM aus", lambda: "lightdm.enable = false" in preview())
finally:
    d.quit()

print("\n" + ("ALLE PRÜFUNGEN BESTANDEN" if not fails else f"FEHLGESCHLAGEN: {fails}"))
sys.exit(1 if fails else 0)
