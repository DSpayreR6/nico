"""Browser-Test: GNOME und Cinnamon lassen sich nicht zusammen ankreuzen
(Martin, VM 2026-12-22: der Rebuild brach ab, beide setzen
NIX_GSETTINGS_OVERRIDES_DIR).

Geprüft:
  1. „Mehrere …“, GNOME angekreuzt: Cinnamon gesperrt, kein Hinweis (einer
     allein ist in Ordnung, Martin 2026-12-22), die übrigen Desktops frei.
  2. GNOME wieder ab: Cinnamon frei, Hinweis weg; umgekehrt genauso.
  3. Eine Datei mit beiden (von Hand, Import): beide bleiben angekreuzt und
     abwählbar, der Hinweis sagt, einen abzuwählen.
  4. Einzelauswahl: kein Hinweis.

Läuft mit der Wegwerf-Config von make_test_config.py (Profil standard).
"""
import os, pathlib, sys, threading, time
ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
from nico.server import create_app
from selenium import webdriver
from selenium.webdriver.chrome.service import Service

PORT = 8870
app = create_app()
threading.Thread(target=lambda: app.run(port=PORT, threaded=True), daemon=True).start()
time.sleep(2)

opts = webdriver.ChromeOptions()
for f in ("--headless=new", "--no-sandbox", "--disable-dev-shm-usage", "--window-size=1600,1200"):
    opts.add_argument(f)
opts.binary_location = os.environ["CHROME_BIN"]
d = webdriver.Chrome(service=Service(os.environ["CHROMEDRIVER"]), options=opts)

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
    time.sleep(5)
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
    check("Cinnamon gesperrt", s["cinnamon"]["off"] and not s["cinnamon"]["on"])
    check("kein Hinweis, solange nur einer angekreuzt ist", not s["hint"])
    free = [k for k in ("kde", "xfce", "cosmic", "i3", "sway", "hyprland") if s[k]["off"]]
    check("übrige Desktops frei", not free, free)
    tick("cinnamon")
    check("Klick auf Cinnamon kreuzt nicht an", not state()["cinnamon"]["on"])

    print("\n2. Wieder abgewählt, dann umgekehrt")
    tick("gnome")
    s = state()
    check("Cinnamon frei, Hinweis weg", not s["cinnamon"]["off"] and not s["hint"])
    tick("cinnamon")
    s = state()
    check("Cinnamon an, GNOME gesperrt, kein Hinweis",
          s["cinnamon"]["on"] and s["gnome"]["off"] and not s["hint"])
    tick("cinnamon")

    print("\n3. Datei mit beiden")
    d.execute_script("setDesktopData({desktop_environment: 'multi', "
                     "desktop_environments: ['gnome', 'cinnamon'], display_manager: 'sddm'});")
    time.sleep(0.2)
    s = state()
    check("beide angekreuzt", s["gnome"]["on"] and s["cinnamon"]["on"])
    check("beide abwählbar", not s["gnome"]["off"] and not s["cinnamon"]["off"])
    check("Hinweis sichtbar", s["hint"])
    tick("cinnamon")
    s = state()
    check("Cinnamon abgewählt, jetzt gesperrt", not s["cinnamon"]["on"] and s["cinnamon"]["off"])
    check("Hinweis nach dem Abwählen weg", not s["hint"])

    print("\n4. Einzelauswahl")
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
