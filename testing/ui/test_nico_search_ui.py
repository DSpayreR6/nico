"""Browser-Test: Tools → „In NiCo suchen“ (Martin, 2026-12-31).

Geprüft: Treffer über Name, ⓘ-Text und NixOS-Namen, nach Bereich gruppiert;
der Klick führt zum Feld (Sektion zu, ausgeblendet, abhängiges Feld), zur
Einstellung und zum Menüpunkt, ohne ihn auszuführen; letzte Suche bleibt.
"""
import json, os, pathlib, sys, threading, time
ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
cfg = pathlib.Path(json.loads((pathlib.Path(os.environ["XDG_CONFIG_HOME"]) / "nico" / "settings.json")
                              .read_text(encoding="utf-8"))["nixos_config_dir"])
from nico.server import create_app
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.keys import Keys
import uiwait

PORT = int(os.environ.get("NICO_UI_PORT", 8885))  # run_all.py gives each test its own
app = create_app()
threading.Thread(target=lambda: app.run(port=PORT, threaded=True), daemon=True).start()
uiwait.wait_port(PORT)
opts = webdriver.ChromeOptions()
for f in ("--headless=new", "--no-sandbox", "--disable-dev-shm-usage", "--window-size=1600,1100"):
    opts.add_argument(f)
opts.binary_location = os.environ["CHROME_BIN"]
d = webdriver.Chrome(service=Service(os.environ["CHROMEDRIVER"]), options=opts)
uiwait.install(d)
SHOTS = os.environ.get("NICO_SHOTS")

fails = []
def check(label, cond, got=None):
    print(("  OK   " if cond else "  FAIL ") + label + ("" if cond or got is None else f"  (war: {got})"))
    if not cond: fails.append(label)

def shot(name):
    if SHOTS: d.save_screenshot(f"{SHOTS}/{name}.png")

def el(i): return d.find_element("id", i)

def start():
    d.get(f"http://127.0.0.1:{PORT}/")
    uiwait.settle(d, 4)
    d.execute_script("document.querySelectorAll('.overlay').forEach(e => e.classList.add('hidden'))")

DE = json.loads((ROOT / "nico/static/lang/de.json").read_text(encoding="utf-8"))

def search(q):
    d.execute_script("SearchWin.close(); document.getElementById('admin-overlay').classList.add('hidden')")
    el("misc-btn").click(); el("nicosearch-btn").click()
    uiwait.settle(d, 3); time.sleep(0.2)
    f = el("searchwin-input"); f.clear(); f.send_keys(q, Keys.ENTER)
    uiwait.settle(d, 3); time.sleep(0.2)
    return d.execute_script("""const out = []; let g = '';
      for (const e of document.querySelectorAll('#searchwin-results > *')) {
        if (e.classList.contains('searchwin-group')) g = e.textContent.trim();
        else out.push([g, e.querySelector('.searchwin-name').textContent, e.querySelector('.hint').textContent]);
      } return out;""")

def go(group, name):
    d.execute_script("""let g = '';
      for (const e of document.querySelectorAll('#searchwin-results > *')) {
        if (e.classList.contains('searchwin-group')) g = e.textContent.trim();
        else if (g === arguments[0] && e.querySelector('.searchwin-name').textContent === arguments[1]) { e.click(); return; }
      } throw new Error('kein Treffer ' + arguments);""", group, name)
    uiwait.settle(d, 4); time.sleep(0.8)
    return d.execute_script("""const s = document.querySelector('.search-spot'), r = s?.getBoundingClientRect();
      return {text: s?.textContent.replace(/\\s+/g, ' ').trim() || null, id: s?.id || '',
              seen: !!r && r.height > 0 && r.top >= 0 && r.bottom <= innerHeight,
              win: !document.getElementById('searchwin-overlay').classList.contains('hidden'),
              toast: document.getElementById('toast-stack')?.textContent || ''};""")

def names(r): return [x[1] for x in r]

try:
    start()
    print("1. Finden")
    r = search("drucker")
    shot("nico_drucker")
    check("Drucker: Druckdienst und Avahi", {t for t in names(r)} >= {DE["field.printing"], DE["field.avahi"]}, r)
    r = search("services.printing")
    check("NixOS-Name", DE["field.printing"] in names(r), r)
    r = search("sprache")
    shot("nico_sprache")
    check("Sprache: mehrere Bereiche, NiCo getrennt vom System", len({x[0] for x in r}) > 1
          and DE["nsearch.lang"] in names(r), r)
    check("Unsinn: nichts", search("qqxxyy") == [])
    empty = d.execute_script("""return NicoSearch._entries().then(l => l.filter(e => !e.label || /undefined|__TODO__|\\{0\\}/.test(
      e.group + e.label + e.texts.join())).map(e => [e.group, e.label, e.texts]))""")
    check("kein Eintrag ohne Namen oder mit Platzhalter", empty == [], empty)
    n = d.execute_script("return NicoSearch._entries().then(l => l.length)")
    check("Panel, Einstellungen und Menüs dabei", n > 150, n)

    print("2. Panel")
    d.execute_script("""const s = document.querySelector('#config-form section[data-section=VIRT]');
      if (!s.classList.contains('collapsed')) toggleSection('VIRT', {scroll: false}); s.classList.add('sec-hidden');""")
    virt = DE["nsearch.panel"].replace("{0}", DE["sec.virtualization"])
    search("podman")
    s = go(virt, DE["field.podman"])
    check("zugeklappt und ausgeblendet: Feld sichtbar, Fenster zu", s["seen"] and not s["win"]
          and DE["field.podman"] in s["text"], s)
    shot("nico_feld")
    search("rootless")
    s = go(virt, DE["field.dockerRootless"])
    check("abhängiges Feld: der Schalter davor, mit Hinweis", s["seen"] and DE["field.docker"] in s["text"]
          and DE["field.dockerRootless"] in s["toast"], s)

    print("3. Einstellungen")
    r = search("github")
    r = search(DE["admin.sections.rowLabel"])
    hit = next(x for x in r if x[1] == DE["admin.sections.rowLabel"])
    s = go(hit[0], hit[1])
    check("Einstellung sichtbar im Admin-Bereich", s["seen"] and DE["admin.sections.rowLabel"] in s["text"], s)
    shot("nico_einstellung")

    print("4. Menü")
    menu = DE["nsearch.menu"].replace("{0}", "NixOS")
    search(DE["header.nixosDryRun"])
    s = go(menu, DE["header.nixosDryRun"])
    check("Menü offen, Eintrag markiert, nichts ausgeführt", s["seen"] and s["text"] == DE["header.nixosDryRun"]
          and d.execute_script("return !document.getElementById('nixos-dropdown').classList.contains('hidden')"), s)
    d.execute_script("closeMenusExcept()")

    print("5. Letzte Suche")
    search("avahi"); el("searchwin-close").click()
    start(); el("misc-btn").click(); el("nicosearch-btn").click(); uiwait.settle(d, 3); time.sleep(0.3)
    check("nach dem Neuladen noch da", el("searchwin-input").get_attribute("value") == "avahi")
    el("searchwin-close").click(); el("misc-btn").click(); el("cfgsearch-btn").click(); uiwait.settle(d, 3)
    check("Config-Suche hat ihre eigene", el("searchwin-input").get_attribute("value") == "")
finally:
    d.quit()

print()
if fails:
    print(f"{len(fails)} FEHLER"); sys.exit(1)
print("ALLE PRÜFUNGEN BESTANDEN")
