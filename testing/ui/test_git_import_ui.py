"""Browser-Test: Config aus einem Repository holen (Martin, 2026-12-23).

Geprüft:
  1. Start-Dialog: vier Wege als Zeilen mit ⓘ und Knopf, „Überspringen“
     darunter; der Repository-Knopf ist bedienbar.
  2. Adresse: eine Browser-Adresse wird zur SSH-Adresse, eine Adresse mit
     .git bleibt (HTTPS für öffentliche Repositories).
  3. Admin → „Config aus einem Repository“: nicht erreichbar → Meldung,
     nichts geändert; erreichbar → Sicherungsfrage mit ZIP-Namen und dem
     Satz, wie getauscht wird → geholt, Dateien und Remote des Repositorys.
  4. Hardware-Dialog: „Neuer Host …“ mit dem Namen dieses Rechners, legt
     erst den Host an, dann seine Hardware-Datei; ohne verwaltete flake.nix
     fehlt der Eintrag.

Läuft mit der Wegwerf-Config von make_test_config.py (Profil standard).
"""
import json, os, pathlib, subprocess, sys, tempfile, threading, time
ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
from nico import config_manager
from nico.server import create_app
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
import uiwait

PORT = int(os.environ.get("NICO_UI_PORT", 8873))  # run_all.py gives each test its own
app = create_app()
threading.Thread(target=lambda: app.run(port=PORT, threaded=True), daemon=True).start()
uiwait.wait_port(PORT)

opts = webdriver.ChromeOptions()
for f in ("--headless=new", "--no-sandbox", "--disable-dev-shm-usage", "--window-size=1600,1200"):
    opts.add_argument(f)
opts.binary_location = os.environ["CHROME_BIN"]
d = webdriver.Chrome(service=Service(os.environ["CHROMEDRIVER"]), options=opts)
uiwait.install(d)

DE = json.loads((ROOT / "nico" / "static" / "lang" / "de.json").read_text(encoding="utf-8"))
CFG = pathlib.Path(config_manager.get_app_settings()["nixos_config_dir"])

ENV = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
       "GIT_COMMITTER_EMAIL": "t@t", "LC_ALL": "C"}
def git(*args, cwd):
    r = subprocess.run(["git", *args], cwd=cwd, env=ENV, capture_output=True, text=True)
    return (r.stdout + r.stderr).strip()

bare = pathlib.Path(tempfile.mkdtemp(prefix="nico-bare-"))
git("init", "-q", "--bare", "-b", "main", str(bare), cwd=bare)
seed = pathlib.Path(tempfile.mkdtemp(prefix="nico-seed-"))
git("init", "-q", "-b", "main", cwd=seed)
(seed / "configuration.nix").write_text('{ ... }: { networking.hostName = "aus-dem-repo"; }\n')
git("add", ".", cwd=seed); git("commit", "-q", "-m", "start", cwd=seed)
git("push", "-q", str(bare), "main", cwd=seed)

fails = []
def check(label, cond, info=""):
    print(("  OK   " if cond else "  FAIL ") + label + (f"  ({info})" if info else ""))
    if not cond:
        fails.append(label)

def dialog_text():
    return d.execute_script("return [...document.querySelectorAll('.overlay:not(.hidden)')].map(o => o.innerText).join('\\n')")

def click_button(label):
    ok = d.execute_script("""const b = [...document.querySelectorAll('.overlay button[data-flow]')]
        .reverse().find(b => b.textContent.trim() === arguments[0]); if (b) b.click(); return !!b;""", label)
    time.sleep(0.8)
    return ok

def set_custom_url(url):
    d.execute_script("""const p = [...document.querySelectorAll('.flow-remote-platform')].pop(); p.value = 'custom';
      p.dispatchEvent(new Event('change', {bubbles: true}));
      const u = [...document.querySelectorAll('.flow-remote-url')].pop(); u.value = arguments[0];
      u.dispatchEvent(new Event('input', {bubbles: true}));""", url)

def wait_for(js, timeout=20):
    end = time.time() + timeout
    while time.time() < end:
        if d.execute_script(js):
            return True
        time.sleep(0.3)
    return False

try:
    d.get(f"http://127.0.0.1:{PORT}/")
    uiwait.settle(d, 5)

    print("1. Start-Dialog: Wege als Zeilen")
    d.execute_script("showImportOverlay(false);")
    uiwait.after(d, 1)
    rows = d.execute_script("""return [...document.querySelectorAll('#import-main-buttons .settings-action-row')]
        .map(r => [r.querySelector('.settings-label').innerText.trim(), !!r.querySelector('.info-tip'),
                   [...r.querySelectorAll('button:not(.info-tip)')].filter(b => !b.classList.contains('hidden')).map(b => b.id)]);""")
    check("vier Zeilen", len(rows) == 4, rows)
    check("jede mit ⓘ und Knopf", all(r[1] and r[2] for r in rows), rows)
    check("Repository-Zeile mit Knopf import-git-btn",
          any("import-git-btn" in r[2] and r[0] == DE["import.srcGit"] for r in rows), rows)
    check("Repository-Knopf bedienbar", d.execute_script("return !document.getElementById('import-git-btn').disabled"))
    check("„Überspringen“ unter den Zeilen", d.execute_script(
        "return !!document.querySelector('#import-main-buttons .import-sources-skip #import-skip-btn')"))
    d.execute_script("document.getElementById('import-overlay').classList.add('hidden');")

    print("\n2. Adresse")
    n = lambda u: d.execute_script("return normalizeRepoUrl(arguments[0])", u)
    check("Browser-Adresse → SSH", n("https://github.com/name/repo") == "git@github.com:name/repo.git", n("https://github.com/name/repo"))
    check("mit Unterseite → SSH", n("https://github.com/name/repo/tree/main") == "git@github.com:name/repo.git")
    check("HTTPS mit .git bleibt", n("https://github.com/name/repo.git") == "https://github.com/name/repo.git")
    check("SSH bleibt", n("git@codeberg.org:a/b.git") == "git@codeberg.org:a/b.git")

    print("\n3. Admin: Config aus einem Repository")
    check("Zeile im Admin-Bereich", d.execute_script("return !!document.getElementById('admin-git-import-btn')"))
    before = (CFG / "configuration.nix").read_text()
    d.execute_script("gitImportFlow();")
    time.sleep(0.8)
    check("Fenster mit Hinweis und Hilfe-Link", DE["import.gitHint"][:30] in dialog_text()
          and d.execute_script("return !!document.querySelector('.overlay a[href=\"/help#k5-6\"]')"))
    check("SSH-Link führt zu 5.5", d.execute_script(
        "return [...document.querySelectorAll('.overlay a[href=\"/help#k5-5\"]')].some(a => a.textContent === arguments[0])",
        DE["git.sshHelpLink"]))
    set_custom_url(str(bare) + "-gibtsnicht")
    click_button(DE["import.gitCheckBtn"])
    wait_for("return [...document.querySelectorAll('.flow-error')].length > 0")
    txt = dialog_text()
    check("nicht erreichbar: Meldung", DE["import.gitCheckFailed"].split("{0}")[0].strip() in txt, txt[-200:])
    check("nichts geändert", (CFG / "configuration.nix").read_text() == before)
    set_custom_url(str(bare))
    click_button(DE["git.setRemoteRetry"])
    first = DE["import.gitBackupConfirm"].split("{0}")[0][:40]
    wait_for("return document.body.innerText.includes(%s)" % json.dumps(first))
    txt = dialog_text()
    check("Sicherungsfrage mit Ablauf-Satz", first in txt, txt[-300:])
    check("ZIP-Name genannt", "nixos-config-" in txt)
    click_button(DE["import.backupYes"])
    # The repository's configuration.nix has no NiCo line: as with every
    # foreign file NiCo asks first whether to restructure it - text mode here.
    if wait_for("return [...document.querySelectorAll('.overlay button')].some(b => b.textContent.trim() === %s)"
                % json.dumps(DE["restructure.rawBtn"]), 30):
        d.execute_script("""[...document.querySelectorAll('.overlay button')]
            .find(b => b.textContent.trim() === arguments[0]).click();""", DE["restructure.rawBtn"])
        uiwait.after(d, 1)
    # Reading this machine's hardware is not released in the test config: NiCo asks.
    wait_for("return document.body.innerText.includes(%s)" % json.dumps(DE["import.gitAskHardware"][:30]), 30)
    check("fragt nach dem Lesen der Hardware", DE["import.gitAskHardware"][:30] in dialog_text(),
          dialog_text()[-300:] + " | " + str([l["message"][:200] for l in d.get_log("browser")][-5:]))
    click_button(DE["dialog.cancel"])
    uiwait.after(d, 1.5)
    check("geholt: Datei aus dem Repository", "aus-dem-repo" in (CFG / "configuration.nix").read_text())
    check("Remote ist das Repository", git("remote", "get-url", "origin", cwd=CFG) == str(bare))
    check("kein .nico-clone übrig", not (CFG / ".nico-clone").exists())
    check("Sicherung im Config-Verzeichnis", any(CFG.glob("nixos-config-*.zip")))

    print("\n4. Hardware-Dialog: Neuer Host")
    data = {"allowed": True, "blocking": True, "action": "pick_host", "this_host": "nix-neu",
            "can_add_host": True, "files": [], "target": None,
            "targets": [{"host": "alt", "path": "hosts/alt/hardware-configuration.nix",
                         "exists": True, "verdict": "mismatch", "is_this_host": False}],
            "sources": [{"id": "etc", "label": "/etc/nixos/hardware-configuration.nix",
                         "usable": True, "verdict": "match", "kind": "etc"}]}
    d.execute_script("""window._calls = [];
      window._origFetch = window.csrfFetch;
      window.csrfFetch = async (url, o) => { window._calls.push([url, o && o.body]);
        return { ok: true, json: async () => ({ success: true, hardware: { blocking: false } }) }; };
      _showHardwareDialog(arguments[0]);""", data)
    time.sleep(0.6)
    opts_ = d.execute_script("return [...document.querySelectorAll('#hw-host option')].map(o => o.value)")
    check("Eintrag „Neuer Host …“", "__new__" in opts_, opts_)
    d.execute_script("""const s = document.getElementById('hw-host'); s.value = '__new__';
      s.dispatchEvent(new Event('change'));""")
    time.sleep(0.3)
    name = d.execute_script("return document.getElementById('hw-new-name')?.value")
    check("Name dieses Rechners vorgeschlagen", name == "nix-neu", name)
    check("Hinweis zum Rechnernamen", DE["hw.newHostHint"][:25] in dialog_text())
    d.execute_script("""const s = document.getElementById('hw-source'); s.value = 'etc';
      s.dispatchEvent(new Event('change'));""")
    time.sleep(0.3)
    d.execute_script("document.getElementById('hw-apply').click();")
    uiwait.after(d, 1)
    calls = [c for c in d.execute_script("return window._calls")
             if c[0] in ("/api/flake/host/add", "/api/hardware/apply")]
    urls = [c[0] for c in calls]
    check("erst Host anlegen, dann Hardware-Datei",
          urls[:2] == ["/api/flake/host/add", "/api/hardware/apply"], urls)
    if len(calls) >= 2:
        check("Host-Name gesendet", json.loads(calls[0][1]).get("name") == "nix-neu", calls[0][1])
        body = json.loads(calls[1][1])
        check("Hardware-Datei für den neuen Host", body.get("host") == "nix-neu"
              and body.get("action") == "replace" and body.get("source") == "etc", body)
    d.execute_script("window.csrfFetch = window._origFetch;")
    d.execute_script("_showHardwareDialog(Object.assign({}, arguments[0], {can_add_host: false}));", data)
    time.sleep(0.5)
    opts_ = d.execute_script("return [...document.querySelectorAll('#hw-host option')].map(o => o.value)")
    check("ohne verwaltete flake.nix: kein „Neuer Host …“", "__new__" not in opts_, opts_)
finally:
    d.quit()

print()
if fails:
    print(f"FEHLGESCHLAGEN: {len(fails)}")
    sys.exit(1)
print("Alle Prüfungen bestanden.")
