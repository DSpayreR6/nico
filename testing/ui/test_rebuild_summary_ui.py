"""Browser-Test: Fenster „Was sich geändert hat“ nach dem Rebuild (Martin, 2026-12-06).

Nach dem Schließen des erfolgreichen Monitors öffnet sich ein eigenes
Fenster. Der Test füllt die Daten des letzten Laufs direkt (kein echter
Rebuild): einmal ohne Freigabe (nur Zahlen, Knopf zum Freigeben), einmal mit
Versionen. Geprüft werden auch die drei Schalter auf dieselbe Einstellung.
Port 8855.
"""
import json, os, pathlib, sys, threading, time

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
from nico.server import create_app
from nico import prebuild, rebuildsummary
from nico.routes import rebuild as rb
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
import uiwait

PORT = int(os.environ.get("NICO_UI_PORT", 8855))  # run_all.py gives each test its own
settings = json.loads((pathlib.Path(os.environ["XDG_CONFIG_HOME"]) / "nico" / "settings.json")
                      .read_text(encoding="utf-8"))
cfg = pathlib.Path(settings["nixos_config_dir"])
(cfg / "configuration.nix").write_text(
    "{ pkgs, ... }: {\n  programs.firefox.enable = true;\n"
    "  environment.systemPackages = with pkgs; [ git ];\n}\n", encoding="utf-8")

prebuild.heavy_builds = lambda drvs, stop=None: [{"name": "solidcraft"}]
rebuildsummary.system_after = lambda mode: "/b"
rebuildsummary.previous_system = lambda new, since, profiles=None: "/a"
rebuildsummary.diff_closures = lambda old, new: rebuildsummary.parse_diff_closures(
    "firefox: 142.0 → 143.0, +5 MiB\nlinux: 6.12.4 → 6.12.6\nlibfoo: 1.0 → 1.1\n")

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

def fill(job, allowed):
    rb._summary.clear()
    rb._summary.update({"job_id": job, "mode": "switch", "hostname": "x", "nixos_dir": str(cfg),
                        "started": 0, "duration": 754,
                        "downloaded": 1288490188, "drvs": ["/nix/store/x-solidcraft.drv"],
                        "allowed": allowed, "old": "/a" if allowed else "", "new": "/b" if allowed else ""})

def close_monitor():
    js("_summaryPending = true; closeRebuild();")
    uiwait.after(d, 1.5)

def dialog_text():
    return js("const m = [...document.querySelectorAll('.overlay .modal')].find(x => x.querySelector('#_sum-close'));"
              "return m ? m.textContent : null;")

def setting():
    return d.execute_async_script(
        "const done = arguments[0]; fetch('/api/app/settings').then(r => r.json())"
        ".then(a => done(a.rebuild_summary)).catch(() => done('err'));")

try:
    d.get(f"http://127.0.0.1:{PORT}/")
    uiwait.settle(d, 4)
    js("document.querySelectorAll('.overlay:not(.hidden)').forEach(o => { if (!o.id) o.remove(); });")

    print("1. Ohne Freigabe: Zahlen und Knopf")
    fill("j1", False)
    close_monitor()
    txt = dialog_text()
    check("Fenster erscheint nach dem Schließen", txt is not None)
    check("Download in GB", bool(txt) and "1.2 GB" in txt, txt)
    check("gebaut: solidcraft", bool(txt) and "solidcraft" in txt, txt)
    check("Freigabe-Knöpfe", bool(js("return !!document.querySelector('.overlay [data-host-read=\"read_host_generations\"]');")))
    check("keine offenen Platzhalter", bool(txt) and "{0}" not in txt and "summary." not in txt, txt)
    check("Dauer 12 min 34 s", bool(txt) and "12 min 34 s" in txt, txt)
    pos = js("const cb = document.getElementById('_sum-off'); const row = cb.closest('label');"
             "const span = row.querySelector('span'); const a = span.getBoundingClientRect(),"
             "  b = cb.closest('.toggle-wrap').getBoundingClientRect();"
             "return {textTop: a.top, switchTop: b.top, textRight: a.right, switchLeft: b.left};")
    check("Schalter rechts neben dem Text, nicht darunter (Martin)",
          abs(pos["textTop"] - pos["switchTop"]) < 12 and pos["switchLeft"] >= pos["textRight"], pos)
    print("1b. Einmal erlauben: Versionen im selben Fenster")
    js("document.querySelector('.overlay [data-host-read-once=\"read_host_generations\"]').click();")
    uiwait.after(d, 1.5)
    txt = dialog_text() or ""
    check("Versionen erscheinen ohne neuen Rebuild", "firefox" in txt and "142.0" in txt and "143.0" in txt, txt)
    js("document.getElementById('_sum-close').click();")
    time.sleep(0.5)
    check("schließt per Knopf", dialog_text() is None)
    close_monitor()
    check("gleicher Lauf: nicht zweimal", dialog_text() is None)

    print("2. Mit Freigabe: Versionen")
    fill("j2", True)
    close_monitor()
    txt = dialog_text() or ""
    rows = js("return [...document.querySelectorAll('.overlay .summary-table tbody tr')]"
              ".map(r => [...r.cells].map(c => c.textContent.trim()));")
    check("Spalten: Programm | vorher | nachher, ohne Pfeil (Martin)",
          ["firefox", "142.0", "143.0"] in rows and "→" not in txt, rows)
    heads = js("const m = document.getElementById('_sum-close').closest('.modal');"
               "return [...m.querySelectorAll('.settings-rubrik')].map(h => h.textContent.trim());")
    check("Kernel und NixOS vor deinen Programmen", len(heads) >= 2 and "Kernel" in heads[0], heads)
    title = js("return document.getElementById('_sum-close').closest('.modal').querySelector('.modal-logo').textContent.trim();")
    check("Titel „Zusammenfassung“", title == "Zusammenfassung", title)
    rest = js("const g = document.getElementById('_sum-rest'); return g ? g.classList.contains('collapsed') : null;")
    check("Rest eingeklappt", rest is True, rest)

    print("3. Künftig nicht mehr anzeigen")
    js("document.getElementById('_sum-off').click(); document.getElementById('_sum-close').click();")
    uiwait.after(d, 1)
    check("Einstellung aus", setting() is False, setting())
    fill("j3", False)
    close_monitor()
    check("kein Fenster mehr", dialog_text() is None)

    print("4. Schalter im Monitor und in der Administration")
    check("Schalter im Monitor vorhanden", bool(js("return !!document.getElementById('rebuild-summary-toggle');")))
    check("Schalter in der Administration vorhanden", bool(js("return !!document.getElementById('setting-rebuild-summary');")))
    js("const e = document.getElementById('setting-rebuild-summary');"
       "if (!e.dataset.listenerAttached) { openAdmin(); }")
    time.sleep(1.5)
    js("const e = document.getElementById('setting-rebuild-summary'); if (!e.checked) e.click();")
    uiwait.after(d, 1)
    check("Administration schaltet wieder ein", setting() is True, setting())
finally:
    d.quit()

print("\n" + ("ALLE PRÜFUNGEN BESTANDEN" if not fails else f"FEHLGESCHLAGEN: {fails}"))
os._exit(1 if fails else 0)
