"""Browser-Test: „Sicherungspunkt anlegen & hochladen“ im Fenster
„Sicherungspunkt (Commit)“ (Martin 2026-12-21).

  1. Repository mit Remote, Abgleich an, automatisches Hochladen aus →
     zweiter Knopf sichtbar, Text aus der Sprachdatei
  2. Klick (ohne Dry-Run) → neuer Sicherungspunkt mit Bezeichnung, im Remote
     angekommen
  3. Automatisches Hochladen an → Knopf weg (der normale lädt schon hoch)
  4. Abgleich mit dem Remote aus (dieser Rechner) → Knopf weg
  5. Ohne Remote → Knopf weg

Eigene Wegwerf-Config mit lokalem Remote (bare). Port 8866.
"""
import json, os, pathlib, subprocess, sys, tempfile, threading, time
ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

xdg = pathlib.Path(tempfile.mkdtemp(prefix="nico-xdg-"))
cfg = pathlib.Path(tempfile.mkdtemp(prefix="nico-cfg-"))
bare = pathlib.Path(tempfile.mkdtemp(prefix="nico-remote-")) / "r.git"
os.environ["XDG_CONFIG_HOME"] = str(xdg)
os.environ["XDG_CACHE_HOME"] = str(xdg / "cache")
(xdg / "nico").mkdir(parents=True)
(xdg / "nico" / "settings.json").write_text(json.dumps(
    {"nixos_config_dir": str(cfg), "language": "de", "options_asked": True, "git_sync": True,
     "git_status_only": False}), encoding="utf-8")
(cfg / "config.json").write_text(json.dumps({"hosts_dir": "hosts"}, indent=2), encoding="utf-8")

from nico import config_manager, generator
from nico.server import create_app

data = config_manager.get_defaults()
data["_flake_mode"] = False
(cfg / "configuration.nix").write_text(generator.generate_configuration_nix(data), encoding="utf-8")

def git(*args, cwd=cfg):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()

env_id = ["-c", "user.name=t", "-c", "user.email=t@t"]
git("init", "-q", "-b", "main")
git("add", "-A"); git(*env_id, "commit", "-qm", "start")
subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], check=True)
git("remote", "add", "origin", str(bare)); git("push", "-q", "-u", "origin", "main")
git("config", "user.name", "t"); git("config", "user.email", "t@t")

from selenium import webdriver
from selenium.webdriver.chrome.service import Service
import uiwait

PORT = int(os.environ.get("NICO_UI_PORT", 8866))  # run_all.py gives each test its own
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

def open_dialog():
    js("closeWriteConfirm(); openWriteConfirm();")
    uiwait.after(d, 1.2)

def push_shown():
    return js("return !document.getElementById('write-push-btn').classList.contains('hidden');")

try:
    d.get(f"http://127.0.0.1:{PORT}/")
    uiwait.settle(d, 5)

    print("1. Mit Remote, Abgleich an, automatisches Hochladen aus")
    open_dialog()
    check("Knopf sichtbar", push_shown())
    check("Text aus der Sprachdatei",
          js("return document.getElementById('write-push-btn').textContent;") == DE["rebuild.commitPush"])

    print("\n2. Klick")
    js("""const h = document.getElementById('hostname');
          h.value = 'kiste'; h.dispatchEvent(new Event('input', {bubbles: true}));
          markConfigDirty();""")
    time.sleep(0.5)
    js("""document.getElementById('write-dryrun-check').checked = false;
          document.getElementById('write-label-input').value = 'mit Hochladen';
          document.getElementById('write-push-btn').click();""")
    uiwait.after(d, 5)
    js("document.querySelectorAll('.overlay:not(.hidden) button').forEach(b => {"
       " if (/OK|Schließen/.test(b.textContent)) b.click(); });")
    local, remote = git("rev-parse", "HEAD"), git("rev-parse", "main", cwd=bare)
    check("Sicherungspunkt mit Bezeichnung", "mit Hochladen" in git("log", "-1", "--format=%s"),
          git("log", "-1", "--format=%s"))
    check("im Remote angekommen", local == remote, (local[:8], remote[:8]))

    print("\n3. Automatisches Hochladen an")
    config_manager.save_config_settings(str(cfg), {"push_after_save": True})
    open_dialog()
    check("Knopf weg", not push_shown())
    config_manager.save_config_settings(str(cfg), {"push_after_save": False})

    print("\n4. Abgleich aus (dieser Rechner)")
    js("_gitSync = false;")
    open_dialog()
    check("Knopf weg", not push_shown())
    js("_gitSync = true;")

    print("\n5. Ohne Remote")
    git("remote", "remove", "origin")
    open_dialog()
    check("Knopf weg", not push_shown())
finally:
    d.quit()

print()
if fails:
    print(f"{len(fails)} FEHLER"); sys.exit(1)
print("ALLE PRÜFUNGEN BESTANDEN")
