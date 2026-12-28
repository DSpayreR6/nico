"""Browser-Test: fremde flake.nix – Grund in Worten und Link zur Hilfe (Martin, 2026-12-06).

Eine flake.nix, die NiCo nicht nachbauen kann (hier `@inputs` im
outputs-Kopf), öffnet im Textmodus; links steht, welcher Teil nicht passt,
und ein Link „Wie wird diese flake.nix panel-fähig?“ führt ins Hilfekapitel.
Bei einem Syntaxfehler (anderer Grund) erscheint der Link nicht.

Legt Config und XDG_CONFIG_HOME selbst an. Port 8857.
"""
import html, json, os, pathlib, re, shutil, sys, tempfile, threading, time
ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

if not shutil.which("nix-instantiate"):
    print("nix-instantiate fehlt – Test übersprungen")
    sys.exit(0)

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
help_html = (ROOT / "nico" / "templates" / "help" / "de.html").read_text(encoding="utf-8")
example = html.unescape(re.search(r'id="help-flake-example"><code>(.*?)</code>', help_html, re.S).group(1))
foreign = example.replace("outputs = { self, nixpkgs, home-manager, sops-nix, ... }:",
                          "outputs = { self, nixpkgs, home-manager, sops-nix, ... }@inputs:", 1)
(cfg / "flake.nix").write_text(foreign, encoding="utf-8")

from nico.server import create_app
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
import uiwait

PORT = int(os.environ.get("NICO_UI_PORT", 8857))  # run_all.py gives each test its own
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

def ui():
    return d.execute_script("""
      const w = document.getElementById('unmappable-hint');
      const a = document.getElementById('unmappable-help');
      return {warn: !!w && !w.classList.contains('hidden'),
              text: document.getElementById('unmappable-text')?.textContent || '',
              link: !!a && !a.classList.contains('hidden'),
              href: a ? a.getAttribute('href') : '', linkText: a ? a.textContent.trim() : ''};""")

try:
    d.get(f"http://127.0.0.1:{PORT}/")
    uiwait.settle(d, 4)
    d.execute_script("document.querySelectorAll('.overlay:not(.hidden)').forEach(o => { if (!o.id) o.remove(); });")
    d.execute_script("Sidebar.selectFile('flake.nix', 'flake.nix', {force: true});")
    uiwait.after(d, 3)

    print("1. Fremde flake.nix")
    st = ui()
    check("Warnung sichtbar", st["warn"], st)
    check("sagt: bleibt im Textmodus", "Textmodus" in st["text"], st["text"])
    check("nennt den Teil (outputs, @inputs)", "outputs" in st["text"] and "@inputs" in st["text"], st["text"])
    check("kein offener Platzhalter", "{0}" not in st["text"] and "sidebar." not in st["text"], st["text"])
    check("Link sichtbar", st["link"], st)
    check("Link zum Hilfekapitel", st["href"] == "/help#k4-flake-panel", st["href"])
    check("Link übersetzt", st["linkText"] and not st["linkText"].startswith("sidebar."), st["linkText"])

    print("2. Syntaxfehler: kein Link")
    (cfg / "flake.nix").write_text(foreign.replace("description =", "description = ;", 1), encoding="utf-8")
    d.execute_script("Sidebar.selectFile('flake.nix', 'flake.nix', {force: true});")
    uiwait.after(d, 3)
    st = ui()
    check("Warnung sichtbar", st["warn"], st)
    check("Link verborgen", not st["link"], st)
finally:
    d.quit()

print("\n" + ("ALLE PRÜFUNGEN BESTANDEN" if not fails else f"FEHLGESCHLAGEN: {fails}"))
os._exit(1 if fails else 0)
