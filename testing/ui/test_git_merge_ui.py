"""Browser-Test: Zusammenführen, wenn ein anderer Rechner inzwischen
hochgeladen hat (Martin 2026-12-26).

  1. Beide Seiten neu, verschiedene Dateien → Startdialog zeigt
     „Beides zusammenführen“; Klick → beide Änderungen lokal, eine Linie
  2. Wieder beide neu → Hochladen abgelehnt, Fenster mit „Zusammenführen und
     hochladen“; Klick → im Remote angekommen
  3. Dieselbe Datei auf beiden Seiten → Karte ohne Knopf, nennt die Datei

Eigene Wegwerf-Config mit lokalem Remote (bare) und zweitem Klon. Port 8871.
"""
import json, os, pathlib, subprocess, sys, tempfile, threading, time
ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

xdg = pathlib.Path(tempfile.mkdtemp(prefix="nico-xdg-"))
cfg = pathlib.Path(tempfile.mkdtemp(prefix="nico-cfg-"))
bare = pathlib.Path(tempfile.mkdtemp(prefix="nico-remote-")) / "r.git"
other = pathlib.Path(tempfile.mkdtemp(prefix="nico-other-")) / "o"
os.environ["XDG_CONFIG_HOME"] = str(xdg)
os.environ["XDG_CACHE_HOME"] = str(xdg / "cache")
for k in ("GIT_AUTHOR_NAME", "GIT_COMMITTER_NAME"):
    os.environ[k] = "t"
for k in ("GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL"):
    os.environ[k] = "t@t"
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
(cfg / "modules").mkdir()
(cfg / "modules" / "milet.nix").write_text("{ ... }: {\n}\n", encoding="utf-8")

def git(*args, cwd=cfg):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True).stdout.strip()

git("init", "-q", "-b", "main"); git("config", "user.name", "t"); git("config", "user.email", "t@t")
git("add", "-A"); git("commit", "-qm", "start")
subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], check=True)
git("remote", "add", "origin", str(bare)); git("push", "-q", "-u", "origin", "main")
subprocess.run(["git", "clone", "-q", str(bare), str(other)], check=True)

def other_commit(path, text, msg):
    git("pull", "-q", "--rebase", cwd=other)
    p = other / path
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    git("add", "-A", cwd=other); git("commit", "-qm", msg, cwd=other); git("push", "-q", cwd=other)

def local_commit(path, text, msg):
    (cfg / path).write_text(text, encoding="utf-8")
    git("add", "-A"); git("commit", "-qm", msg)

from selenium import webdriver
from selenium.webdriver.chrome.service import Service
import uiwait

PORT = int(os.environ.get("NICO_UI_PORT", 8871))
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

def wait(cond, secs=10):
    end = time.time() + secs
    while time.time() < end:
        try:
            if js(cond):
                return True
        except Exception:
            pass
        time.sleep(0.3)
    return False

co_base = (cfg / "configuration.nix").read_text(encoding="utf-8")
try:
    print("1. Startdialog: Beides zusammenführen")
    other_commit("modules/milet.nix", "{ ... }: {\n  # milet\n}\n", "milet: thales")
    local_commit("configuration.nix", co_base + "# desktop\n", "NiCo: rebuild succeeded")
    d.get(f"http://127.0.0.1:{PORT}/")
    check("Karte erscheint", wait("return !!document.querySelector('[data-card=\"merge\"]')", 15))
    title = js("return document.querySelector('[data-card=\"merge\"]').closest('.git-guard-card')"
               ".querySelector('.git-guard-card-title').textContent")
    check("Titel aus der Sprachdatei", title == DE["git.guard.s2.mergeTitle"], title)
    js("document.querySelector('[data-card=\"merge\"]').click()")
    uiwait.after(d, 4)
    check("beide Änderungen lokal", "# milet" in (cfg / "modules/milet.nix").read_text()
          and "# desktop" in (cfg / "configuration.nix").read_text())
    check("eine Linie, lokaler obenauf", git("rev-list", "--merges", "HEAD") == ""
          and git("log", "-1", "--format=%s") == "NiCo: rebuild succeeded")
    check("kein Startdialog mehr", wait("return !document.querySelector('[data-card]')", 10))
    git("push", "-q")

    print("\n2. Hochladen abgelehnt → Zusammenführen und hochladen")
    time.sleep(1)
    other_commit("modules/milet.nix", "{ ... }: {\n  # milet 2\n}\n", "milet: 2")
    local_commit("configuration.nix", (cfg / "configuration.nix").read_text() + "# desktop 2\n",
                 "NiCo: local 2")
    js("gitPushManual()")
    check("Knopf im Fehlerfenster", wait("return !!document.getElementById('_push-err-merge')", 15))
    label = js("return document.getElementById('_push-err-merge').textContent")
    check("Knopf-Text aus der Sprachdatei", label == DE["git.pushMergeBtn"], label)
    js("document.getElementById('_push-err-merge').click()")
    wait("return !document.getElementById('_push-err-merge')", 15)
    time.sleep(2)
    check("im Remote angekommen", git("rev-parse", "HEAD") == git("rev-parse", "main", cwd=bare))
    check("beide Seiten drin", "# milet 2" in (cfg / "modules/milet.nix").read_text()
          and "# desktop 2" in (cfg / "configuration.nix").read_text())

    print("\n3. Dieselbe Datei auf beiden Seiten")
    cur = (cfg / "configuration.nix").read_text()
    other_commit("configuration.nix", cur + "# milet co\n", "milet: co")
    local_commit("configuration.nix", cur + "# desktop co\n", "NiCo: co")
    d.get(f"http://127.0.0.1:{PORT}/")
    check("Startdialog ohne Zusammenführen-Knopf",
          wait("return !!document.querySelector('[data-card=\"send\"]')", 15)
          and not js("return !!document.querySelector('[data-card=\"merge\"]')"))
    page = js("return document.body.innerText")
    check("nennt die Datei", "configuration.nix" in page and DE["git.guard.s2.mergeTitle"] in page)
finally:
    d.quit()

print("\n" + ("ALLE PRÜFUNGEN BESTANDEN" if not fails else f"FEHLGESCHLAGEN: {len(fails)}"))
sys.exit(1 if fails else 0)
