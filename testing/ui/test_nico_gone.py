"""Browser-Test: NiCo von außen beendet (VM-Test Martin, 2026-12-20).

Beendet NiCo Tray NiCo, bleibt die offene Seite stehen und sieht aus, als
liefe NiCo noch. Jetzt merkt die Seite am ausbleibenden Lebenszeichen
(core.js, reportPageState, alle 5 s), dass NiCo weg ist. Ein Beenden kündigt
NiCo vorher an – dann dieselbe Meldung wie nach ⏻; ohne Ankündigung
(Absturz) eine andere (Martin 2026-12-20). Läuft NiCo wieder, lädt sich die
Seite selbst neu – nur bei einem anderen NiCo: Beim Beenden antwortet das
alte noch einige Sekunden, das hielt die Seite für einen Neustart, lud neu
und landete im Einrichtungsassistenten (Laptop-Test 2026-12-21, Teil 2b);
ebenso wenig führt ein NiCo, das beim Laden der Seite fehlt, dorthin (Teil 5).

NiCo läuft hier als Server, der sich anhalten und neu starten lässt.
Port 8861.
"""
import json, os, pathlib, secrets, sys, threading, time

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
from nico import server as nico_server
from nico.server import create_app
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
import uiwait
from werkzeug.serving import make_server

PORT = int(os.environ.get("NICO_UI_PORT", 8861))  # run_all.py gives each test its own
DE = json.loads((ROOT / "nico" / "static" / "lang" / "de.json").read_text(encoding="utf-8"))
DONE, LOST = DE["quit.done"], DE["quit.lost"]

# Reloaded = marker gone and the page done: the sidebar stands far above
# core.js in index.html, so it alone can show before core.js runs - a flag set
# then (step 4: nicoLeaving) was reset by core.js loading (failed under -j 8).
RELOADED = ("return window._marker === undefined && document.readyState === 'complete'"
            " && !!document.getElementById('sidebar');")

def start(new_instance=True):
    # A new NiCo process has a new instance id; the page reloads only then.
    if new_instance:
        nico_server._INSTANCE = secrets.token_hex(8)
    srv = make_server("127.0.0.1", PORT, create_app(), threaded=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv

srv = start()
time.sleep(1)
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

def wait(cond, seconds):
    end = time.time() + seconds
    while time.time() < end:
        try:
            if cond():
                return True
        except Exception:
            pass
        time.sleep(0.25)
    return False

try:
    d.get(f"http://127.0.0.1:{PORT}/")
    # A fixed pause on purpose: section 2 times the page's 5 s beat, and
    # its phase follows the page load - settle() moved it, the message then
    # came after 8 s instead of 5 (2026-12-28).
    time.sleep(4)
    js("window._marker = 1;")

    print("1. NiCo läuft: die Seite bleibt")
    time.sleep(11)
    check("keine Meldung, solange NiCo antwortet", DONE not in js("return document.body.innerText;"))

    print("1b. Passwortfenster: die Seite meldet „wartet auf dich“ (NiCo Tray gelb/rot)")
    js("window._pw = promptSudoPassword();")
    check("sofort gemeldet", wait(lambda: nico_server.waiting_for_user() == "sudo", 3), nico_server.waiting_for_user())
    js("document.getElementById('sudo-cancel-btn').click();")
    check("Abbrechen nimmt es zurück", wait(lambda: nico_server.waiting_for_user() == "", 3), nico_server.waiting_for_user())

    print("2. NiCo beendet (angekündigt, wie aus NiCo Tray)")
    nico_server._quit_at = time.monotonic()
    t0 = time.time()
    shown = wait(lambda: DONE in js("return document.body.innerText;"), 10)
    check("Meldung „NiCo wurde beendet“", shown, js("return document.body.innerText.slice(0, 200);"))
    check("nach höchstens etwa 5 s", time.time() - t0 <= 7, round(time.time() - t0, 1))
    print("2b. Das alte NiCo antwortet beim Beenden noch: kein Neuladen")
    time.sleep(8)
    check("Seite nicht neu geladen", js("return window._marker === 1;"))
    check("kein Einrichtungsassistent", not js(
        "const e = document.getElementById('setup-overlay'); return !!e && !e.classList.contains('hidden');"))
    srv.shutdown(); srv.server_close()
    nico_server._quit_at = None
    time.sleep(11)
    check("bleibt bei „beendet“ (kein Absturz-Text)",
          DONE in js("return document.body.innerText;") and LOST not in js("return document.body.innerText;"))

    print("3. NiCo wieder gestartet")
    srv = start()
    reloaded = wait(lambda: js(RELOADED), 15)
    check("Seite lädt sich selbst neu", reloaded)
    check("Meldung weg", DONE not in js("return document.body.innerText;"))
    time.sleep(3)
    js("window._marker = 1;")

    print("3b. NiCo ohne Ankündigung weg (Absturz)")
    srv.shutdown(); srv.server_close()
    t0 = time.time()
    shown = wait(lambda: LOST in js("return document.body.innerText;"), 20)
    check("Meldung „antwortet nicht mehr“", shown, js("return document.body.innerText.slice(0, 200);"))
    check("nach höchstens etwa 10 s", time.time() - t0 <= 12, round(time.time() - t0, 1))
    check("nicht „wurde beendet“", DONE not in js("return document.body.innerText;"))
    srv = start()
    check("lädt nach dem Neustart neu",
          wait(lambda: js(RELOADED), 15))

    print("4. Neustart aus der Seite: keine Beendet-Meldung dazwischen")
    # The page just reloaded: its start has to be through, or the server goes
    # away under checkStatus, and that is step 5, not a restart.
    check("Seite fertig gestartet", wait(lambda: js("return document.readyState === 'complete' && !!_pageInstance;"), 15))
    time.sleep(1)
    js("nicoLeaving = true;")
    srv.shutdown(); srv.server_close()
    time.sleep(12)
    check("keine Meldung beim eigenen Neustart",
          DONE not in js("return document.body.innerText;") and LOST not in js("return document.body.innerText;"))
    srv = start(new_instance=False)

    print("5. NiCo fehlt beim Start der Seite: Meldung statt Einrichtungsassistent")
    time.sleep(3)
    js("nicoLeaving = false;")
    srv.shutdown(); srv.server_close()
    js("checkStatus();")
    shown = wait(lambda: LOST in js("return document.body.innerText;"), 4)
    check("Meldung „antwortet nicht mehr“", shown, js("return document.body.innerText.slice(0, 200);"))
    check("kein Einrichtungsassistent", not js("return !!document.getElementById('setup-overlay');"))
    srv = start()
finally:
    d.quit()
    srv.shutdown()

print()
if fails:
    print(f"{len(fails)} FEHLER"); sys.exit(1)
print("ALLE PRÜFUNGEN BESTANDEN")
