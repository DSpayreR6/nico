"""Browser-Test: Kernel-Auswahl im Abschnitt Boot (2026-12-12).

Prüft, was sich nur im echten Browser zeigt:

  * „Neuester“ aus der Datei steht nach dem Laden in der Auswahl, das Feld
    für „Manuell“ ist verborgen
  * „Manuell“ blendet das Feld ein; 6.12 erscheint in der Vorschau als
    linuxPackages_6_12
  * eine falsche Schreibweise wird rot markiert und nicht in die Vorschau
    geschrieben
  * Speichern schreibt den Namen in die Datei, Neuladen zeigt ihn wieder
  * setzt ein Nix-Brick den Kernel, ist die Auswahl gesperrt und der
    Hinweis sichtbar
  * das ⓘ trägt den Hilfetext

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

from nico import config_manager, generator, nix_parser    # noqa: E402
from nico.server import create_app                        # noqa: E402
from selenium import webdriver                            # noqa: E402
from selenium.webdriver.common.by import By               # noqa: E402
from selenium.webdriver.chrome.service import Service     # noqa: E402
import uiwait

CONF = cfg / "configuration.nix"
start = config_manager.get_defaults()
start.update({"hostname": "kernel-test", "boot_loader": "systemd-boot",
              "boot_kernel": "latest"})
CONF.write_text(generator.generate_configuration_nix(start), encoding="utf-8")
(cfg / "hardware-configuration.nix").write_text(
    '{ ... }:\n{\n  fileSystems."/" = { device = "/dev/sda1"; fsType = "ext4"; };\n}\n',
    encoding="utf-8")

PORT = int(os.environ.get("NICO_UI_PORT", 8812))  # run_all.py gives each test its own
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

def choose(value):
    js("""const s = document.getElementById('boot_kernel'); s.value = arguments[0];
          s.dispatchEvent(new Event('change', {bubbles: true}));""", value)
    uiwait.after(d, 2)            # the preview is debounced

def type_manual(text):
    js("""const i = document.getElementById('boot_kernel_manual'); i.value = arguments[0];
          i.dispatchEvent(new Event('input', {bubbles: true}));""", text)
    uiwait.after(d, 2)

def kernel_in(text):
    return [a.value_text.strip() for a in nix_parser.assignments(text)
            if tuple(a.path) == ("boot", "kernelPackages")]

def preview():
    return js("return document.getElementById('preview-configuration').dataset.sourceCode || '';")

def save():
    return d.execute_async_script("const done = arguments[0]; saveConfig().then(done, () => done(false));")

disk = lambda: CONF.read_text(encoding="utf-8")

try:
    load()

    print("\n1. Nach dem Laden")
    check("Auswahl = Neuester", lambda: val("boot_kernel") == "latest")
    check("Feld für Manuell verborgen", lambda: hidden("boot-kernel-manual-detail"))
    check("Sperrhinweis verborgen", lambda: hidden("boot-kernel-in-brick"))
    check("Auswahl frei", lambda: d.find_element(By.ID, "boot_kernel").is_enabled())
    check("ⓘ mit Hilfetext", lambda: js(
        "return document.querySelector('label[for=boot_kernel] .info-tip').dataset.tip") == "field.kernelInfo")

    print("\n2. Manuell")
    choose("manual")
    check("Feld eingeblendet", lambda: not hidden("boot-kernel-manual-detail"))
    type_manual("6.12")
    check("keine Fehlermeldung", lambda: hidden("boot-kernel-manual-error"))
    check("Vorschau: linuxPackages_6_12", lambda: kernel_in(preview()) == ["pkgs.linuxPackages_6_12"])

    print("\n3. Falsche Schreibweise")
    type_manual("6.12.3")
    check("Fehlermeldung sichtbar", lambda: not hidden("boot-kernel-manual-error"))
    check("Feld als ungültig markiert", lambda: js(
        "return !document.getElementById('boot_kernel_manual').validity.valid"))
    check("Vorschau ohne kernelPackages", lambda: kernel_in(preview()) == [])

    print("\n4. Speichern und neu laden")
    type_manual("linuxPackages_zen")
    check("Fehlermeldung wieder weg", lambda: hidden("boot-kernel-manual-error"))
    check("Speichern meldet Erfolg", lambda: save() is True)
    check("Datei: linuxPackages_zen", lambda: kernel_in(disk()) == ["pkgs.linuxPackages_zen"])
    load()
    check("nach dem Laden: Manuell", lambda: val("boot_kernel") == "manual")
    check("nach dem Laden: Name im Feld", lambda: val("boot_kernel_manual") == "linuxPackages_zen")
    check("nach dem Laden: Feld sichtbar", lambda: not hidden("boot-kernel-manual-detail"))
    choose("lts")
    check("LTS: Feld verborgen", lambda: hidden("boot-kernel-manual-detail"))
    check("LTS: Vorschau ohne kernelPackages", lambda: kernel_in(preview()) == [])

    print("\n5. Nix-Brick setzt den Kernel")
    data = {**start, "boot_kernel": "lts", "brick_blocks": {"my-kernel": {
        "section": "BOOT", "order": 1, "inactive": False,
        "text": "  # <brick: BOOT / #1 my-kernel>\n"
                "  boot.kernelPackages = lib.mkForce pkgs.linuxPackages_hardened;\n"
                "  # </brick: my-kernel>\n"}}}
    CONF.write_text(generator.generate_configuration_nix(data), encoding="utf-8")
    load()
    check("Auswahl gesperrt", lambda: not d.find_element(By.ID, "boot_kernel").is_enabled())
    check("Sperrhinweis sichtbar", lambda: not hidden("boot-kernel-in-brick"))
    check("Hinweis nennt den Nix-Brick", lambda: "Nix-Brick" in d.find_element(
        By.ID, "boot-kernel-in-brick").get_attribute("textContent"))
    check("Speichern", lambda: save() is True)
    check("Datei: nur die Zeile aus dem Brick",
          lambda: kernel_in(disk()) == ["lib.mkForce pkgs.linuxPackages_hardened"])
finally:
    d.quit()

print("\n" + ("ALLE PRÜFUNGEN BESTANDEN" if not fails else f"FEHLGESCHLAGEN: {fails}"))
sys.exit(1 if fails else 0)
