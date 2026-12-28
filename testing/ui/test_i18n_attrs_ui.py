"""Browser-Test: fest deutsche title/placeholder übersetzt (Martin 2026-12-26).

  1. Englisch: Vorschlagstexte (Kernel-Parameter, Plymouth, Schriftarten,
     Benutzer) und Schließen-Knöpfe auf Englisch
  2. Einklapp-Knöpfe behalten Symbol und Beschriftung (data-i18n stand am
     Knopf selbst und ersetzte seinen Inhalt) und sehen überall gleich aus:
     ein Symbol, Text ohne Pfeilzeichen
  3. „Zeile n“ im Fenster verschachtelter Nix-Brix übersetzt

Eigene Wegwerf-Config. Port 8880.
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
    {"nixos_config_dir": str(cfg), "language": "en", "options_asked": True, "git_sync": False}),
    encoding="utf-8")
(cfg / "config.json").write_text(json.dumps({"hosts_dir": "hosts"}), encoding="utf-8")

from nico import config_manager, generator
from nico.server import create_app

data = config_manager.get_defaults()
data["_flake_mode"] = False
(cfg / "configuration.nix").write_text(generator.generate_configuration_nix(data), encoding="utf-8")
(cfg / "hardware-configuration.nix").write_text("{ ... }: { }\n", encoding="utf-8")

from selenium import webdriver
from selenium.webdriver.chrome.service import Service
import uiwait

PORT = int(os.environ.get("NICO_UI_PORT", 8880))  # run_all.py gives each test its own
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

EN = json.loads((ROOT / "nico" / "static" / "lang" / "en.json").read_text(encoding="utf-8"))
try:
    d.get(f"http://127.0.0.1:{PORT}/")
    uiwait.settle(d, 5)

    print("1. Vorschlagstexte und Knopf-Hinweise")
    ph = lambda i: js(f"return document.getElementById('{i}').placeholder")  # noqa: E731
    check("Kernel-Parameter", ph("boot_kernel_params") == EN["field.kernelParamsPlaceholder"], ph("boot_kernel_params"))
    check("Plymouth", ph("plymouth_theme") == EN["field.plymouthThemePlaceholder"], ph("plymouth_theme"))
    check("Schriftarten", ph("fonts_extra") == EN["field.fontsExtraPlaceholder"], ph("fonts_extra"))
    t = js("return document.getElementById('pkg-close-btn').title")
    check("Schließen-Knopf", t == EN["dialog.close"], t)
    users = js("return [...document.querySelectorAll('.eu-description, .eu-username')].map(e => e.placeholder)")
    check("Benutzer-Felder", EN["users.descPlaceholder"] in users and EN["users.namePlaceholder"] in users, users)

    print("\n2. Einklapp-Knöpfe im flake.nix-Panel")
    b = js("const b = document.getElementById('flake-collapse-all-btn');"
           "return [b.title, b.querySelectorAll('span').length]")
    check("Titel englisch, Symbol und Text noch da", b == [EN["sections.collapseAllTitle"], 2], b)
    # All four alike (Martin 2026-12-26): one icon, the text without the old
    # arrow character - the form's Collapse once showed text only, the
    # others icon and arrow twice.
    looks = js("return ['collapse-all-btn','expand-all-btn','flake-collapse-all-btn','flake-expand-all-btn']"
               ".map(i => { const b = document.getElementById(i);"
               "return [b.querySelectorAll('.ni-icon').length, b.textContent.trim()] })")
    want = [[1, EN["sections.collapseAll"]], [1, EN["sections.expandAll"]]] * 2
    check("alle vier gleich: ein Symbol, Text ohne Pfeil", looks == want
          and not any(c in EN["sections.collapseAll"] + EN["sections.expandAll"] for c in "↑↓"), looks)

    print("\n3. Verschachtelte Nix-Brix")
    js("_showNestedBricksModal([{line: 7, outer: 'a', inner: 'b'}], 'existing')")
    time.sleep(0.5)
    txt = js("return document.body.innerText")
    check("Line 7", "Line 7" in txt and "Zeile" not in txt)
finally:
    d.quit()

print("\n" + ("ALLE PRÜFUNGEN BESTANDEN" if not fails else f"FEHLGESCHLAGEN: {len(fails)}"))
sys.exit(1 if fails else 0)
