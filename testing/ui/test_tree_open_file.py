"""Browser-Test: Umbenennen und Löschen der offenen Datei mit ungespeichertem Text.

Gefunden 2026-12-31 beim Abgleich mit dem NiCo Terminal: Umbenennen fragte
„Datei inzwischen geändert“ zum alten Namen, der Text fehlte in der neuen
Datei; nach dem Löschen blieb der Editor der gelöschten Datei stehen.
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
data = config_manager.get_defaults(); data["_flake_mode"] = False
(cfg / "configuration.nix").write_text(generator.generate_configuration_nix(data), encoding="utf-8")
(cfg / "modules").mkdir()
lines = ["{ config, pkgs, ... }:", "{", "  # Kommentar"]
lines += [f"  services.dienst{i}.enable = true;" for i in range(80)]
lines += ["  networking.firewall.allowedTCPPorts = [ 22 ];  # " + "lang " * 60 + "ENDWORT", "}"]
(cfg / "modules" / "lang.nix").write_text("\n".join(lines) + "\n", encoding="utf-8")

from selenium import webdriver
from selenium.webdriver.chrome.service import Service
import uiwait

PORT = int(os.environ.get("NICO_UI_PORT", 8827))  # run_all.py gives each test its own
app = create_app()
threading.Thread(target=lambda: app.run(port=PORT, threaded=True), daemon=True).start()
uiwait.wait_port(PORT)
opts = webdriver.ChromeOptions()
for f in ("--headless=new", "--no-sandbox", "--disable-dev-shm-usage", "--window-size=1400,900"):
    opts.add_argument(f)
opts.binary_location = os.environ["CHROME_BIN"]
d = webdriver.Chrome(service=Service(os.environ["CHROMEDRIVER"]), options=opts)
uiwait.install(d)

fails = []
def check(label, cond, got=None):
    print(("  OK   " if cond else "  FAIL ") + label + ("" if cond or got is None else f"  (war: {got})"))
    if not cond: fails.append(label)


M = cfg / "modules"

def names(): return sorted(x.name for x in cfg.glob("*") if x.is_dir()) + sorted(x.name for x in cfg.glob("mod*/*"))

def typed(path, text):
    d.execute_script("Sidebar.selectFile(arguments[0], arguments[0].split('/').pop(), {force: true})", path)
    uiwait.settle(d, 4); time.sleep(0.5)
    d.execute_script("""document.getElementById('set-type-overlay').classList.add('hidden');
      const ta = document.getElementById('raw-file-editor'); ta.value += arguments[0];
      ta.dispatchEvent(new Event('input', {bubbles: true}));""", text)

def act(path, label, value=None):
    d.execute_script("""const [p, l, v] = arguments; nicoPrompt = async () => v; nicoConfirm = async () => true;
      [...document.querySelectorAll('.tree-file, .tree-dir')].find(e => e.dataset.path === p)
        .querySelector('.tree-menu-btn').click();
      [...document.querySelectorAll('button')].find(b => b.textContent.trim() === l && b.closest('[class*=menu]')).click();""",
                     path, label, value)
    uiwait.settle(d, 4); time.sleep(1.2)
    d.execute_script("document.getElementById('set-type-overlay').classList.add('hidden')")

def state():
    return d.execute_script("""return {
      label: document.querySelector('#active-file-label bdi')?.textContent || '',
      ask: !document.getElementById('outside-overlay').classList.contains('hidden'),
      raw: document.getElementById('raw-file-editor')?.value ?? null, dirty: Sidebar.hasUnsaved()};""")

try:
    d.get(f"http://127.0.0.1:{PORT}/"); uiwait.settle(d, 4)
    print("1. Umbenennen")
    typed("modules/lang.nix", "# GETIPPT\n")
    act("modules/lang.nix", "Umbenennen", "neu.nix")
    s = state()
    check("Text steht in der umbenannten Datei", "# GETIPPT" in (M / "neu.nix").read_text(encoding="utf-8"))
    check("keine Frage zum alten Namen", not s["ask"], s["ask"])
    check("offen unter dem neuen Namen, nichts ungespeichert", s["label"] == "modules/neu.nix" and not s["dirty"], s["label"])
    check("die alte ist weg", not (M / "lang.nix").exists())

    print("2. Verzeichnis umbenennen")
    typed("modules/neu.nix", "# ZWEI\n")
    act("modules", "Umbenennen", "module")
    s = state()
    check("die offene Datei zieht mit", s["label"] == "module/neu.nix"
          and "# ZWEI" in (cfg / "module" / "neu.nix").read_text(encoding="utf-8"), s["label"])
    check("altes Verzeichnis kommt nicht zurück", not M.exists(), names())

    print("3. Löschen")
    typed("module/neu.nix", "# TOT\n")
    act("module/neu.nix", "Löschen")
    s = state()
    check("Datei weg, configuration.nix offen", not (cfg / "module" / "neu.nix").exists()
          and s["label"] == "configuration.nix", s["label"])
    check("Editor der gelöschten Datei weg", s["raw"] is None and not s["ask"], s)
    d.execute_script("return Sidebar.saveActive()"); uiwait.settle(d, 4); time.sleep(0.5)
    check("Speichern bringt sie nicht zurück", not (cfg / "module" / "neu.nix").exists())
    check("configuration.nix ohne fremden Text", "# TOT" not in (cfg / "configuration.nix").read_text(encoding="utf-8"))
finally:
    d.quit()

print()
if fails:
    print(f"{len(fails)} FEHLER"); sys.exit(1)
print("ALLE PRÜFUNGEN BESTANDEN")
