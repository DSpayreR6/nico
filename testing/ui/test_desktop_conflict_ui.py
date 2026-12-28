"""Browser-Test: GNOME und Cinnamon zusammen angekreuzt – Hinweis, keine
Sperre (Martin, VM 2026-12-22: der Rebuild brach ab, beide setzen
NIX_GSETTINGS_OVERRIDES_DIR; ein gesperrter Kasten ohne Begründung
verwirrte, der Hinweis gehört nur zu beiden).

Geprüft:
  1. „Mehrere …“, GNOME angekreuzt: nichts gesperrt, kein Hinweis.
  2. Cinnamon dazu: beide an, Hinweis sichtbar mit Text.
  3. Cinnamon wieder ab: Hinweis weg (der gemeldete Fall); umgekehrt genauso.
  4. Eine Datei mit beiden (von Hand, Import): beide angekreuzt, Hinweis.
  5. Einzelauswahl: kein Hinweis.

Läuft mit der Wegwerf-Config von make_test_config.py (Profil standard).
"""
import os, pathlib, sys, threading, time
ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
from nico.server import create_app
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
import uiwait

PORT = int(os.environ.get("NICO_UI_PORT", 8870))  # run_all.py gives each test its own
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
def check(label, cond, info=""):
    print(("  OK   " if cond else "  FAIL ") + label + (f"  ({info})" if info else ""))
    if not cond:
        fails.append(label)

STATE = """const st = {};
document.querySelectorAll('.de-check').forEach(cb => st[cb.value] = {on: cb.checked, off: cb.disabled});
const h = document.getElementById('desktop-conflict-hint');
st.hint = !!h && !h.classList.contains('hidden') && h.getClientRects().length > 0;
st.text = h ? h.textContent.trim() : '';
return st;"""

def state():
    return d.execute_script(STATE)

def tick(value):
    """A real click on the box's label, as a user would."""
    d.execute_script("""const cb = document.querySelector('.de-check[value="' + arguments[0] + '"]');
      cb.scrollIntoView({block: 'center'});""", value)
    el = d.execute_script("return document.querySelector('.de-check[value=\"' + arguments[0] + '\"]')"
                          ".closest('label')", value)
    el.click()
    time.sleep(0.2)

try:
    d.get(f"http://127.0.0.1:{PORT}/")
    uiwait.settle(d, 5)
    d.execute_script("""document.querySelectorAll('.collapsed').forEach(e => e.classList.remove('collapsed'));
      const s = document.getElementById('desktop_environment');
      s.value = 'multi'; s.dispatchEvent(new Event('change', {bubbles: true}));
      document.querySelectorAll('.de-check').forEach(cb => { cb.checked = false; });
      syncDesktopChoice();""")
    time.sleep(0.3)

    print("1. GNOME angekreuzt")
    tick("gnome")
    s = state()
    check("GNOME an", s["gnome"]["on"])
    locked = [k for k, v in s.items() if isinstance(v, dict) and v["off"]]
    check("kein Desktop gesperrt", not locked, locked)
    check("kein Hinweis, solange nur einer angekreuzt ist", not s["hint"])

    print("\n2. Cinnamon dazu")
    tick("cinnamon")
    s = state()
    check("beide an", s["gnome"]["on"] and s["cinnamon"]["on"])
    check("Hinweis sichtbar und mit Text", s["hint"] and "Cinnamon" in s["text"], s["text"][:60])

    print("\n3. Wieder abgewählt, dann umgekehrt")
    tick("cinnamon")
    s = state()
    check("Cinnamon ab: Hinweis weg", not s["cinnamon"]["on"] and not s["hint"])
    tick("cinnamon"); tick("gnome")
    s = state()
    check("GNOME ab, Cinnamon an: kein Hinweis", s["cinnamon"]["on"] and not s["gnome"]["on"] and not s["hint"])
    tick("cinnamon")

    print("\n4. Datei mit beiden")
    d.execute_script("setDesktopData({desktop_environment: 'multi', "
                     "desktop_environments: ['gnome', 'cinnamon'], display_manager: 'sddm'});")
    time.sleep(0.2)
    s = state()
    check("beide angekreuzt", s["gnome"]["on"] and s["cinnamon"]["on"])
    check("Hinweis sichtbar", s["hint"])

    print("\n5. Einzelauswahl")
    d.execute_script("setDesktopData({desktop_environment: 'gnome'});")
    time.sleep(0.2)
    check("kein Hinweis", not state()["hint"])
finally:
    d.quit()

print()
if fails:
    print(f"FEHLGESCHLAGEN: {len(fails)}")
    sys.exit(1)
print("Alle Prüfungen bestanden.")
