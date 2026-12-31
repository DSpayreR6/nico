"""Browser-Test: Config-Verwaltung (Martin, 2026-12-23).

Geprüft:
  1. Kopfzeile: Symbol „Tools“ mit genau einem Eintrag „Config-Verwaltung“.
  2. Fenster: oben, abgesetzt, die eigene Config; darunter „Fremde Configs“
     (noch keine); „Weitere Config einrichten“.
  3. Neue Config einrichten → „Für einen anderen Rechner“: Assistent mit
     Hinweis und Abbrechen; im
     Start-Dialog fehlt die Zeile „Dieser Rechner (/etc/nixos)“; danach ist
     die neue Config offen, als fremde markiert, Rebuild gesperrt.
  4. Rebuild bei fremder Config: Meldung statt Rebuild-Dialog.
  5. Fenster bei fremder Config: „Als eigene festlegen“ an der offenen,
     „Öffnen“ an der eigenen; Öffnen wechselt zurück, Markierung weg.
  6. Entfernen: nur aus der Liste, Dateien bleiben.
  7. Neue Config einrichten → „Als neue eigene Config“: Hinweis dazu; nach
     dem Neustart für sie fragt NiCo „Als eigene festlegen?“ (einmal);
     Abbrechen lässt sie fremd.

Läuft mit der Wegwerf-Config von make_test_config.py (Profil standard).
"""
import json, os, pathlib, sys, tempfile, threading, time
ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
from nico import config_manager
from nico.server import create_app
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
import uiwait

PORT = int(os.environ.get("NICO_UI_PORT", 8874))  # run_all.py gives each test its own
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
OWN = pathlib.Path(config_manager.get_app_settings()["nixos_config_dir"])
OTHER = pathlib.Path(tempfile.mkdtemp(prefix="nico-oma-")) / "oma"

fails = []
def check(label, cond, info=""):
    print(("  OK   " if cond else "  FAIL ") + label + (f"  ({info})" if info else ""))
    if not cond:
        fails.append(label)

def dialog_text():
    return d.execute_script("return [...document.querySelectorAll('.overlay:not(.hidden)')].map(o => o.innerText).join('\\n')")

def click_flow(label):
    ok = d.execute_script("""const b = [...document.querySelectorAll('.overlay button[data-flow]')]
        .reverse().find(b => b.textContent.trim() === arguments[0]); if (b) b.click(); return !!b;""", label)
    time.sleep(0.8)
    return ok

def rows():
    return d.execute_script("""return [...document.querySelectorAll('.cfgmgr-row')].map(r => ({
        own: !!r.closest('.cfgmgr-own'), path: r.querySelector('.cfgmgr-path').textContent,
        btns: [...r.querySelectorAll('button')].map(b => b.dataset.cfgAct)}));""")

def click_row(path, act):
    d.execute_script("""const r = [...document.querySelectorAll('.cfgmgr-row')]
        .find(r => r.querySelector('.cfgmgr-path').textContent === arguments[0]);
        r.querySelector(`button[data-cfg-act="${arguments[1]}"]`).click();""", path, act)
    uiwait.after(d, 1)

def wait_for(js, timeout=20):
    end = time.time() + timeout
    while time.time() < end:
        try:
            if d.execute_script(js):
                return True
        except Exception:
            pass
        time.sleep(0.3)
    return False

def mark_page():
    d.execute_script("window.__oldPage = true")

def wait_app():
    wait_for("return !window.__oldPage", 30)
    wait_for("return typeof _ownConfig !== 'undefined' && !document.getElementById('app').classList.contains('hidden')"
             " && !!document.getElementById('config-dir-label').textContent", 30)
    time.sleep(2)

def answer_start_dialogs():
    """A fresh config may ask "Umbauen?" for files it does not know."""
    for _ in range(3):
        time.sleep(1)
        ok = d.execute_script("""const b = [...document.querySelectorAll('.overlay:not(.hidden) button')]
            .find(b => b.textContent.trim() === arguments[0]); if (b) b.click(); return !!b;""",
            DE["restructure.rawBtn"])
        if not ok:
            break

try:
    d.get(f"http://127.0.0.1:{PORT}/")
    wait_app()

    print("1. Kopfzeile")
    items = d.execute_script("return [...document.querySelectorAll('#misc-dropdown button')].map(b => b.textContent.trim())")
    check("Symbol Tools vorhanden", d.execute_script("return !!document.querySelector('#misc-btn .ni-icon-boxes')"))
    check("Einträge: Config-Verwaltung und die drei Suchen",
          items == [DE["header.cfgMgr"], DE["csearch.title"], DE["osearch.title"], DE["nsearch.title"]], items)

    print("\n2. Fenster")
    d.execute_script("document.getElementById('misc-btn').click()")
    time.sleep(0.3)
    d.execute_script("document.getElementById('cfgmgr-btn').click()")
    uiwait.after(d, 1.2)
    r = rows()
    check("eine Zeile, die eigene, oben abgesetzt", len(r) == 1 and r[0]["own"] and r[0]["path"] == str(OWN), r)
    txt = dialog_text()
    check("Rubriken „Eigene Config“ und „Fremde Configs“",
          DE["cfgmgr.ownHead"].upper() in txt.upper() and DE["cfgmgr.otherHead"].upper() in txt.upper(), txt[:200])
    check("„Keine fremden Configs.“", DE["cfgmgr.noOther"] in txt)

    print("\n3. Neue Config für einen anderen Rechner")
    click_flow(DE["cfgmgr.add"])
    check("Frage: wofür", DE["cfgmgr.addAsk"] in dialog_text())
    click_flow(DE["cfgmgr.addForOther"])
    check("Assistent offen", d.execute_script("return !document.getElementById('setup-overlay').classList.contains('hidden')"))
    check("Hinweis und Abbrechen sichtbar", d.execute_script(
        "return !document.getElementById('setup-add-other-hint').classList.contains('hidden')"
        " && !document.getElementById('setup-cancel-btn').classList.contains('hidden')"))
    d.execute_script("document.getElementById('nixos-dir-input').value = arguments[0];"
                     "document.getElementById('setup-btn').click();", str(OTHER))
    wait_for("return !document.getElementById('setup-confirm').classList.contains('hidden')", 10)
    d.execute_script("document.getElementById('confirm-yes-btn').click()")
    wait_for("return !document.getElementById('import-overlay').classList.contains('hidden')", 15)
    etc_row_hidden = d.execute_script(
        "return document.getElementById('import-look-btn').closest('.settings-action-row').classList.contains('hidden')")
    check("Start-Dialog ohne „Dieser Rechner (/etc/nixos)“", etc_row_hidden)
    check("die anderen Wege da", d.execute_script(
        "return !document.getElementById('import-manual-btn').closest('.settings-action-row').classList.contains('hidden')"))
    check("keine Hardware-Datei dieses Rechners", not (OTHER / "hardware-configuration.nix").exists())
    (OTHER / "configuration.nix").write_text("{ ... }: { networking.hostName = \"oma\"; }\n")
    mark_page()
    d.execute_script("document.getElementById('import-skip-btn').click()")
    wait_app()
    answer_start_dialogs()
    check("neue Config offen", d.execute_script("return document.getElementById('config-dir-label').textContent") == str(OTHER))
    check("als fremde markiert", d.execute_script("return !!document.getElementById('config-role-badge')"))
    check("Rebuild-Eintrag gesperrt", d.execute_script("return document.getElementById('nixos-rebuild-btn').disabled"))
    check("eigene bleibt die eigene", config_manager.own_config_dir() == str(OWN), config_manager.own_config_dir())

    check("keine Rückfrage mehr offen", not dialog_text().strip(), dialog_text()[:120])

    print("\n4. Rebuild bei fremder Config")
    d.execute_script("openRebuild('switch')")
    uiwait.after(d, 1)
    txt = dialog_text()
    check("Meldung statt Rebuild-Dialog", DE["errors.ERR_NOT_OWN_CONFIG"] in txt, txt[-200:])
    d.execute_script("[...document.querySelectorAll('.overlay:not(.hidden) .dialog-actions button')].pop()?.click()")
    time.sleep(0.5)

    print("\n5. Fenster bei fremder Config")
    d.execute_script("openConfigManager()")
    uiwait.after(d, 1.2)
    r = rows()
    other_row = next((x for x in r if x["path"] == str(OTHER)), None)
    own_row = next((x for x in r if x["path"] == str(OWN)), None)
    check("fremde: „Als eigene festlegen“", other_row and other_row["btns"] == ["own"], r)
    check("eigene: „Öffnen“", own_row and own_row["own"] and own_row["btns"] == ["open"], r)
    mark_page()
    click_row(str(OWN), "open")
    # /etc/nixos of the machine running the test may point elsewhere: the
    # offer to switch it is right, the test leaves it as it is.
    click_flow(DE["admin.adm.moveLater"])
    wait_app()
    answer_start_dialogs()
    lbl = d.execute_script("return document.getElementById('config-dir-label').textContent")
    check("zurück bei der eigenen", lbl == str(OWN), f"{lbl} / {dialog_text()[:300]}")
    check("Markierung weg, Rebuild frei", d.execute_script(
        "return !document.getElementById('config-role-badge') && !document.getElementById('nixos-rebuild-btn').disabled"))

    print("\n6. Entfernen")
    d.execute_script("openConfigManager()")
    uiwait.after(d, 1.2)
    check("fremde: „Öffnen“ und „Entfernen“",
          next(x for x in rows() if x["path"] == str(OTHER))["btns"] == ["open", "remove"], rows())
    click_row(str(OTHER), "remove")
    click_flow(DE["cfgmgr.remove"])
    uiwait.after(d, 1)
    check("aus der Liste", [x["path"] for x in rows()] == [str(OWN)], rows())
    check("Dateien bleiben", (OTHER / "configuration.nix").is_file())
    click_flow(DE["dialog.close"])

    print("\n7. Neue eigene Config dieses Rechners")
    NEWOWN = pathlib.Path(tempfile.mkdtemp(prefix="nico-neu-"))
    (NEWOWN / "configuration.nix").write_text("{ ... }: { }\n")
    d.execute_script("openConfigManager()")
    uiwait.after(d, 1.2)
    click_flow(DE["cfgmgr.add"])
    click_flow(DE["cfgmgr.addForOwn"])
    check("Hinweis „neue eigene“", d.execute_script(
        "return document.getElementById('setup-add-other-hint').textContent") == DE["cfgmgr.addHintOwn"])
    mark_page()
    d.execute_script("document.getElementById('nixos-dir-input').value = arguments[0];"
                     "document.getElementById('setup-btn').click();", str(NEWOWN))
    wait_app()
    want = DE["cfgmgr.makeOwnAsk"].split("{0}")[1][:40]
    answer_start_dialogs()
    asked = wait_for(f"return document.body.innerText.includes({json.dumps(want)})", 10)
    check("fragt „Als eigene festlegen?“", asked, dialog_text()[:200])
    click_flow(DE["dialog.cancel"])
    check("Abbrechen: bleibt fremd", config_manager.own_config_dir() == str(OWN), config_manager.own_config_dir())
    mark_page()
    d.refresh()
    wait_app()
    answer_start_dialogs()
    check("fragt nur einmal", want not in dialog_text(), dialog_text()[:300])
finally:
    d.quit()

print()
if fails:
    print(f"FEHLGESCHLAGEN: {len(fails)}")
    for f in fails:
        print("  -", f)
    sys.exit(1)
print("Alle Prüfungen bestanden.")
