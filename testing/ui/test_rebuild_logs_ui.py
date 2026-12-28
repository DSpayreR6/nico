"""Browser-Test: Rebuild-Logs (Log-Archiv, manifest 0.31.0 Teil 1, 2026-12-20).

  1. NixOS-Aktionen → „Rebuild-Logs“ zeigt die Liste, neueste zuerst, mit
     ✓/✗, Modus, Host, Datum und Größe; Zeilen wie in der Zeitmaschine
  2. „Anzeigen“ öffnet das Log im Betrachter
  3. leeres Archiv: Hinweis statt Liste
  4. Schalter „Rebuild-Log immer schreiben“ ist weg

Standard-Profil, Port 8863.
"""
import json, os, pathlib, sys, threading, time

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
from nico import rebuildlog
from nico.server import create_app
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
import uiwait

PORT = int(os.environ.get("NICO_UI_PORT", 8863))  # run_all.py gives each test its own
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

def open_logs():
    js("document.querySelectorAll('.overlay:not(.hidden)').forEach(o => { if (o.id !== 'viewer-overlay') o.classList.add('hidden'); });")
    js("document.getElementById('nixos-btn').click();")
    time.sleep(0.3)
    js("document.getElementById('nixos-logs-btn').click();")
    uiwait.after(d, 1)

try:
    d.get(f"http://127.0.0.1:{PORT}/")
    uiwait.settle(d, 4)

    print("3. leeres Archiv")
    open_logs()
    check("Hinweis", DE["logs.empty"] in js("return document.getElementById('viewer-content').innerText;"),
          js("return document.getElementById('viewer-content').innerText;"))
    js("closeViewer();")

    print("1. Liste")
    t0 = time.mktime((2026, 12, 20, 14, 3, 12, 0, 0, -1))
    rebuildlog.log_dir().mkdir(parents=True, exist_ok=True)
    rebuildlog.new_path("switch", "", True, t0).write_text("erster Lauf\nalles gut")
    rebuildlog.new_path("boot", "laptop", False, t0 + 60).write_text("error: kaputt")
    open_logs()
    check("Menüeintrag heißt wie in der Sprachdatei",
          js("return document.getElementById('nixos-logs-btn').textContent.trim();") == DE["header.nixosLogs"])
    check("Titel", js("return document.getElementById('viewer-title').textContent;") == DE["logs.title"])
    rows = js("return [...document.querySelectorAll('#viewer-content .rollback-item')].map(r => r.innerText);")
    check("zwei Zeilen", len(rows) == 2, rows)
    check("neueste zuerst, ✗ fehlgeschlagen mit Host", rows and "✗" in rows[0] and "boot · laptop" in rows[0]
          and DE["logs.failed"] in rows[0] and "2026-12-20 14:04:12" in rows[0], rows)
    check("✓ erfolgreich", len(rows) > 1 and "✓" in rows[1] and DE["logs.ok"] in rows[1], rows)
    check("Größe", len(rows) > 1 and "B" in rows[1], rows)
    check("Zeilen wie in der Zeitmaschine", js("return !!document.querySelector('#viewer-content .rollback-list .rollback-item .rollback-btn');"))

    print("2. Anzeigen")
    d.save_screenshot(os.environ.get("SHOT", "/dev/null")) if os.environ.get("SHOT") else None
    js("document.querySelectorAll('#viewer-content [data-log]')[1].click();")
    uiwait.after(d, 1)
    check("Log im Betrachter", "erster Lauf" in js("return document.getElementById('viewer-content').innerText;"),
          js("return document.getElementById('viewer-content').innerText.slice(0, 100);"))
    check("Titel mit Datum", "14:03:12" in js("return document.getElementById('viewer-title').textContent;"))
    js("closeViewer();")

    print("4. Einstellung")
    check("Schalter weg", js("return document.getElementById('setting-rebuild-log');") is None)
finally:
    d.quit()

print()
if fails:
    print(f"{len(fails)} FEHLER"); sys.exit(1)
print("ALLE PRÜFUNGEN BESTANDEN")
