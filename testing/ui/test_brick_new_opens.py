"""Browser-Test: ein neu eingefügter Brick öffnet sofort seinen Editor.

Martin, 2026-12-18: nach dem Einfügen stand der Brick „erst mal da“ und war
optisch schwer zu finden. Abschnitte starten zugeklappt, der neue Brick lag
oft in einem geschlossenen; die Suche nahm außerdem den ersten Treffer im
DOM, auch in einem verborgenen Vorschau-Reiter. Geprüft für
configuration.nix (zwei Abschnitte) und die Home-Manager-Datei:
  - Abschnitt und Brick offen, Editor offen, Eingabefeld fokussiert,
  - der Editor liegt im sichtbaren Bereich,
  - Abbrechen schließt ihn, der Brick bleibt.
"""
import os, pathlib, sys, threading, time
ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
from nico.server import create_app
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
import uiwait

PORT = int(os.environ.get("NICO_UI_PORT", 8815))  # run_all.py gives each test its own
app = create_app()
threading.Thread(target=lambda: app.run(port=PORT, threaded=True), daemon=True).start()
uiwait.wait_port(PORT)

opts = webdriver.ChromeOptions()
for f in ("--headless=new", "--no-sandbox", "--disable-dev-shm-usage", "--window-size=1400,800"):
    opts.add_argument(f)
opts.binary_location = os.environ["CHROME_BIN"]
d = webdriver.Chrome(service=Service(os.environ["CHROMEDRIVER"]), options=opts)
uiwait.install(d)

fails = []
def check(label, cond, got=None):
    print(("  OK   " if cond else "  FAIL ") + label + ("" if cond or got is None else f"  (war: {got})"))
    if not cond:
        fails.append(label)

def open_file(path):
    el = d.execute_script("return document.querySelector(`.tree-file[data-path='${arguments[0]}']`)", path)
    d.execute_script("arguments[0].click()", el)
    uiwait.after(d, 2.5)

def insert(name, section):
    d.execute_script("openBrixInsert()")
    time.sleep(0.3)
    d.execute_script("""document.getElementById('brix-name-input').value = arguments[0];
        const s = document.getElementById('brix-section-select'); s.value = arguments[1];
        if (s.value !== arguments[1]) throw new Error('Abschnitt fehlt: ' + arguments[1]);
        document.getElementById('brix-insert-confirm-btn').click();""", name, section)
    uiwait.after(d, 3)
    return d.execute_script("""
        const name = arguments[0];
        const wraps = [...document.querySelectorAll('.code-brix[data-brick-name]')]
          .filter(el => el.dataset.brickName === name);
        const wrap = wraps.find(el => el.querySelector('.brix-inline-editor'));
        const ta = wrap && wrap.querySelector('.brix-inline-textarea');
        const r = ta && ta.getBoundingClientRect();
        const sec = wrap && wrap.closest('.code-section');
        return {found: wraps.length, editor: !!wrap,
                focused: !!ta && document.activeElement === ta,
                visible: !!r && r.height > 0 && r.top >= 0 && r.top < window.innerHeight,
                sectionOpen: !sec || !sec.classList.contains('collapsed'),
                overlay: !document.getElementById('brix-insert-overlay').classList.contains('hidden')};
    """, name)

try:
    d.get(f"http://127.0.0.1:{PORT}/")
    uiwait.settle(d, 4)

    for path, name, section in (("configuration.nix", "neu-tail", "TAIL"),
                                ("configuration.nix", "neu-dienste", "SERV"),
                                ("home/martin.nix", "neu-hm", "TAIL")):
        print(f"\n{path}: Brick „{name}“ in {section}")
        open_file(path)
        r = insert(name, section)
        check("Dialog geschlossen", not r["overlay"], r)
        check("Brick in der Vorschau", r["found"] >= 1, r)
        check("Abschnitt offen", r["sectionOpen"], r)
        check("Editor offen", r["editor"], r)
        check("Eingabefeld fokussiert", r["focused"], r)
        check("Editor im sichtbaren Bereich", r["visible"], r)
        closed = d.execute_script("""
            const ed = document.querySelector('.brix-inline-editor');
            if (!ed) return false;
            ed.querySelector('.btn-secondary').click();
            return !document.querySelector('.brix-inline-editor')
                && [...document.querySelectorAll('.code-brix[data-brick-name]')]
                     .some(el => el.dataset.brickName === arguments[0]);""", name)
        check("Abbrechen schließt den Editor, Brick bleibt", closed)
finally:
    d.quit()

print()
if fails:
    print(f"{len(fails)} FEHLER")
    sys.exit(1)
print("Alle Prüfungen bestanden.")
