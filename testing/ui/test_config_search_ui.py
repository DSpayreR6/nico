"""Browser-Test: Tools → „Config durchsuchen“ (Martin, 2026-12-31).

Geprüft:
  1. Fenster über das Tools-Menü, Suche mit Enter, Dateinamen und Fundstellen
     mit Zeilennummer, Begriff markiert.
  2. Klick auf eine Fundstelle: Datei geht auf, die normale Suche ist offen,
     Begriff eingetragen, genau dieser Treffer – im Textmodus ausgewählt, in
     der Panel-Vorschau markiert und sichtbar.
  3. Wieder öffnen: Begriff, Haken und Liste sind da, letzter Treffer markiert;
     auch nach dem Neuladen der Seite (gemerkt bis NiCo endet).
  4. Haken „sonstige Dateien“: Datei zum Lesen über der Liste.
  5. Suche nach einer Zahl trifft nicht die Zeilennummern der Vorschau.
  6. Kleines Fenster: Suchfeld bleibt sichtbar, die Liste scrollt.

Start wie die anderen Browser-Tests (testing/ui/README.md), Profil standard.
"""
import json, os, pathlib, sys, threading, time
ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
cfg = pathlib.Path(json.loads((pathlib.Path(os.environ["XDG_CONFIG_HOME"]) / "nico" / "settings.json")
                              .read_text(encoding="utf-8"))["nixos_config_dir"])
(cfg / "modules").mkdir(exist_ok=True)
(cfg / "modules" / "pipewire.nix").write_text(
    "{ ... }: {\n  services.pipewire.enable = true;\n" + "\n" * 80
    + "  services.pipewire.jack.enable = true;\n  # <b>pipewire</b>\n}\n", encoding="utf-8")
(cfg / "sound.sh").write_text("#!/bin/sh\n" * 60 + "pipewire --version\n", encoding="utf-8")

from nico.server import create_app
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.keys import Keys
import uiwait

PORT = int(os.environ.get("NICO_UI_PORT", 8884))  # run_all.py gives each test its own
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

def open_win():
    el("misc-btn").click(); el("cfgsearch-btn").click()
    uiwait.settle(d, 3); time.sleep(0.2)

def rows():
    return d.execute_script("""return [...document.querySelectorAll('#searchwin-results > *')].map(e => ({
      hit: e.classList.contains('searchwin-hit'), text: e.textContent, visited: e.classList.contains('visited'),
      marks: e.querySelectorAll('mark').length}));""")

def click_hit(part):
    d.execute_script("""[...document.querySelectorAll('.searchwin-hit')]
      .find(e => e.textContent.includes(arguments[0])).click();""", part)
    uiwait.settle(d, 4); time.sleep(0.5)

def state():
    return d.execute_script("""
      const ta = document.querySelector('#raw-file-view textarea');
      const mk = document.querySelector('mark.search-match-active'), r = mk?.getBoundingClientRect();
      return {q: document.getElementById('search-input').value,
              count: document.getElementById('search-count').textContent,
              sel: ta ? ta.value.slice(ta.selectionStart, ta.selectionEnd) : null,
              line: ta ? ta.value.slice(0, ta.selectionStart).split('\\n').length : null,
              top: ta ? ta.scrollTop : null, ctx: mk?.parentElement?.closest('pre')?.textContent.length || 0,
              visible: !!r && r.top > 0 && r.bottom < innerHeight,
              win: !document.getElementById('searchwin-overlay').classList.contains('hidden')};""")

try:
    start()
    print("1. Fenster")
    open_win()
    check("offen, Cursor im Feld", state()["win"] and d.switch_to.active_element.get_attribute("id") == "searchwin-input")
    el("searchwin-input").send_keys("PIPEWIRE", Keys.ENTER)
    uiwait.settle(d, 3); time.sleep(0.2)
    r = rows()
    check("Dateiname gefunden", r[0]["text"].startswith("Dateinamen") and r[1]["text"] == "modules/pipewire.nix", r)
    check("Fundstellen mit Zeile", any(x["hit"] and "Zeile 83" in x["text"] and "jack" in x["text"] for x in r), r)
    check("Begriff markiert", all(x["marks"] for x in r if x["hit"]), r)
    check("Code bleibt Text, kein HTML", any("<b>pipewire</b>" in x["text"] for x in r), r)
    check("Skript ohne Haken nicht dabei", not any("sound.sh" in x["text"] for x in r))
    shot("suche")

    print("2. Übergabe an die normale Suche")
    click_hit("jack")
    s = state()
    d.execute_script("document.getElementById('set-type-overlay').classList.add('hidden')")
    check("Fenster zu, Begriff eingetragen", not s["win"] and s["q"] == "PIPEWIRE", s)
    check("zweiter von drei Treffern", s["count"] == "2/3", s)
    check("im Text ausgewählt, Zeile 83, hingescrollt", s["sel"] == "pipewire" and s["line"] == 83 and s["top"] > 200, s)
    shot("treffer_text")

    print("3. Wieder öffnen")
    open_win()
    r = rows()
    check("Begriff und Liste sind da", el("searchwin-input").get_attribute("value") == "PIPEWIRE" and len(r) > 3, r)
    check("letzter Treffer markiert", [x["text"] for x in r if x["visited"]] and
          "jack" in [x["text"] for x in r if x["visited"]][0], r)
    el("searchwin-close").click()
    check("Schließen", not state()["win"])

    print("4. Sonstige Dateien")
    open_win()
    d.execute_script("document.querySelector('#searchwin-options [data-key=other]').click()")
    uiwait.settle(d, 3); time.sleep(0.2)
    check("Haken sucht gleich neu", any("sound.sh" in x["text"] for x in rows()), rows())
    click_hit("--version")
    v = d.execute_script("""const a = document.querySelector('#viewer-content .searchwin-at');
      const o = document.getElementById('viewer-overlay'), r = a?.getBoundingClientRect();
      const top = r && document.elementFromPoint(r.left + 60, r.top + 5);
      return {open: !o.classList.contains('hidden'), text: a?.textContent, seen: !!top && o.contains(top)};""")
    check("zum Lesen über der Liste, an der Stelle", v["open"] and "61" in v["text"] and v["seen"], v)
    shot("nur_lesen")
    el("viewer-close-btn").click()
    check("danach ist die Liste noch da", state()["win"] and len(rows()) > 3)
    start(); open_win()
    check("nach dem Neuladen: Begriff und Haken", el("searchwin-input").get_attribute("value") == "PIPEWIRE"
          and d.execute_script("return document.querySelector('#searchwin-options [data-key=other]').checked"))

    print("5. Panel-Vorschau")
    f = el("searchwin-input"); f.clear(); f.send_keys("host-brick-zwei"); el("searchwin-go").click()
    uiwait.settle(d, 3); time.sleep(0.2)
    last = [x["text"] for x in rows() if x["hit"]][-1]
    click_hit(last)
    s = state()
    check("Host-Datei im Panel: letzter Treffer, sichtbar markiert",
          s["q"] == "host-brick-zwei" and s["count"].split("/")[0] == s["count"].split("/")[1] and s["visible"], (s, last))
    shot("treffer_panel")
    n = d.execute_script("""Search.openAt('7', null);
      return {inNums: document.querySelectorAll('.line-nums mark').length,
              count: document.getElementById('search-count').textContent};""")
    check("Zahl trifft keine Zeilennummern", n["inNums"] == 0, n)
    d.execute_script("Search.close()")

    print("5b. Zeilennummern wie in der Datei, Leerzeile hinter dem Kopf")
    nr = cfg / "modules" / "nummern.nix"
    nr.write_text("# nico-version: nd#00000000#r\n\n{ ... }: {\n" + "  # x\n" * 70 + "  ziel = 1;\n}\n",
                  encoding="utf-8")
    zeile = nr.read_text(encoding="utf-8").split("\n").index("  ziel = 1;") + 1
    d.execute_script("Sidebar.revealLine('modules/nummern.nix', arguments[0], 3)", zeile)
    uiwait.settle(d, 4); time.sleep(0.4)
    z = d.execute_script("""const ta = document.getElementById('raw-file-editor');
      const own = ta.value.slice(0, ta.selectionStart).split('\\n').length;
      const nums = document.querySelector('.raw-line-nums').firstChild.textContent.split('\\n');
      const h = document.querySelector('.raw-header-nums'), n = document.querySelector('.raw-line-nums');
      return {text: ta.value.split('\\n')[own - 1], num: nums[own - 1], head: h.textContent,
              first: nums[0], hw: h.getBoundingClientRect().right, nw: n.getBoundingClientRect().right};""")
    check("Sprung trifft die Zeile", z["text"] == "  ziel = 1;", z)
    check("Nummer wie in der Datei, Kopf zählt mit", z["num"] == str(zeile) and z["head"] == "1" and z["first"] == "2", z)
    top = d.execute_script("""const r = document.createRange();
      r.selectNodeContents(document.querySelector('.raw-header-pre'));
      const q = document.createRange(); q.selectNodeContents(document.querySelector('.raw-header-nums'));
      return Math.abs(r.getBoundingClientRect().top - q.getBoundingClientRect().top);""")
    check("Kopfzeile auf Höhe ihrer Nummer", top < 2, top)
    check("Nummern stehen untereinander", abs(z["hw"] - z["nw"]) < 1.5, z)
    d.execute_script("document.getElementById('raw-file-editor').scrollTop = 0")
    shot("nummern")
    d.execute_script("""const ta = document.getElementById('raw-file-editor');
      ta.value = ta.value.replace('ziel = 1', 'ziel = 2'); ta.dispatchEvent(new Event('input', {bubbles: true}));
      return Sidebar.saveActive();""")
    uiwait.settle(d, 4); time.sleep(0.3)
    neu = nr.read_text(encoding="utf-8").split("\n")
    check("Speichern lässt die Leerzeile stehen", neu[1] == "" and neu[zeile - 1] == "  ziel = 2;", neu[:3])

    print("6. Kleines Fenster")
    d.set_window_size(900, 480)
    open_win()
    f = el("searchwin-input"); f.clear(); f.send_keys("e"); el("searchwin-go").click()
    uiwait.settle(d, 3); time.sleep(0.3)
    g = d.execute_script("""const b = document.getElementById('searchwin-results');
      const i = document.getElementById('searchwin-input').getBoundingClientRect();
      return {scroll: b.scrollHeight > b.clientHeight, h: b.clientHeight, bottom: b.getBoundingClientRect().bottom,
              top: i.top, win: innerHeight};""")
    check("Feld sichtbar, Liste scrollt", g["scroll"] and g["h"] > 60 and g["top"] > 0 and g["bottom"] <= g["win"], g)
    shot("klein")
    errs = [e for e in d.get_log("browser") if e["level"] == "SEVERE"]
    check("keine Fehler in der Konsole", not errs, errs)
finally:
    d.quit()
print("\n" + ("ALLE PRÜFUNGEN BESTANDEN" if not fails else f"FEHLGESCHLAGEN: {len(fails)}"))
sys.stdout.flush()
os._exit(1 if fails else 0)
