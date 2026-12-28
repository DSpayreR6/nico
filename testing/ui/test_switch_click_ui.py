"""Browser-Test: ein Klick auf einen Schalter mit ⓘ legt ihn um (Martin,
2026-12-21: „da kann ich den Schalter gar nicht betätigen, weil der Kontext
immer auf das I läuft“).

Ursache: ein <label> ohne `for` gehört zum ersten bedienbaren Element darin –
dem ⓘ vor dem unsichtbaren Kästchen. 50 von 70 Schaltern öffneten so das
Infofenster statt umzuschalten. Die bisherigen Tests schalteten per Skript
und sahen das nicht; dieser klickt echt.

Geprüft:
  1. Jede Beschriftung mit ⓘ und Feld gehört zu ihrem Feld, nicht zum ⓘ –
     auch verborgene (Rebuild-Fenster) und die des Admin-Bereichs.
  2. Echter Klick auf die Schalterbahn jedes sichtbaren Schalters mit ⓘ:
     umgelegt, kein Infofenster; zweiter Klick legt ihn zurück.
  3. Klick aufs ⓘ öffnet das Infofenster und lässt den Schalter, wie er ist.
  4. Eine später eingefügte Zeile wird ebenso verbunden.

Läuft mit der Wegwerf-Config von make_test_config.py (Profil standard).
"""
import os, pathlib, sys, threading, time
ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
from nico.server import create_app
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
import uiwait

PORT = int(os.environ.get("NICO_UI_PORT", 8868))  # run_all.py gives each test its own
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

WRONG = """return [...document.querySelectorAll('label')].filter(l =>
  l.querySelector('.info-tip') && l.querySelector('input:not([type=hidden]), select, textarea')
  && !(l.control && !l.control.classList.contains('info-tip') && l.contains(l.control)))
  .map(l => (l.querySelector('input, select, textarea').id || '?'))"""

def popup():
    return d.execute_script("return !!document.querySelector('.info-tip-popup')")

def close_popup():
    d.execute_script("document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape'}))")

try:
    d.get(f"http://127.0.0.1:{PORT}/")
    uiwait.settle(d, 5)

    print("1. Beschriftung gehört zum Feld")
    n = d.execute_script("return [...document.querySelectorAll('label')].filter(l => "
                         "l.querySelector('.info-tip') && l.querySelector('input[type=checkbox]')).length")
    check("Schalter mit ⓘ gefunden", n > 60, n)
    wrong = d.execute_script(WRONG)
    check("keine Beschriftung zeigt aufs ⓘ", not wrong, wrong)
    check("Rebuild-Fenster: Schalter gehört zur Zeile",
          d.execute_script("return document.getElementById('rebuild-poweroff-row').control?.id")
          == "rebuild-poweroff-toggle")

    print("\n2. Echter Klick auf die Schalterbahn")
    d.execute_script("""document.querySelectorAll('.collapsed').forEach(e => e.classList.remove('collapsed'))""")
    ids = d.execute_script("""return [...document.querySelectorAll('label')].filter(l =>
        l.querySelector('.info-tip') && l.querySelector('input[type=checkbox][id]'))
      .map(l => l.querySelector('input[type=checkbox]').id)""")
    clicked, bad = 0, []
    for cid in ids:
        track = d.execute_script("""const i = document.getElementById(arguments[0]);
          const t = i.closest('label')?.querySelector('.toggle-track');
          if (!t || !t.getClientRects().length || i.disabled) return null;
          t.scrollIntoView({block: 'center'}); return t;""", cid)
        if track is None:
            continue
        before = d.execute_script("return document.getElementById(arguments[0]).checked", cid)
        try:
            track.click()
        except Exception as e:
            bad.append(f"{cid}: {type(e).__name__}")
            continue
        time.sleep(0.15)
        after = d.execute_script("return document.getElementById(arguments[0]).checked", cid)
        opened = popup()
        # A switch can open a question (e.g. remove packages): close it.
        d.execute_script("""document.querySelectorAll('.overlay:not(.hidden) [data-action=cancel], '
          + '.overlay:not(.hidden) .btn-cancel').forEach(b => b.click())""")
        if after == before or opened:
            bad.append(f"{cid}: umgelegt={after != before} Infofenster={opened}")
            close_popup()
            continue
        clicked += 1
        track.click()
        time.sleep(0.15)
    check("sichtbare Schalter geklickt", clicked > 40, clicked)
    check("jeder umgelegt, kein Infofenster", not bad, bad)

    print("\n3. Klick aufs ⓘ")
    d.execute_script("document.getElementById('ssh').closest('label').scrollIntoView({block: 'center'})")
    before = d.execute_script("return document.getElementById('ssh').checked")
    d.execute_script("return document.getElementById('ssh').closest('label').querySelector('.info-tip')").click()
    time.sleep(0.3)
    check("Infofenster offen", popup())
    check("Schalter unverändert", d.execute_script("return document.getElementById('ssh').checked") == before)
    close_popup()

    print("\n4. Später eingefügte Zeile")
    ok = d.execute_async_script("""const done = arguments[0];
      const l = document.createElement('label'); l.className = 'toggle-row';
      l.innerHTML = '<span><span>X</span><button type="button" class="info-tip" data-tip="info.label"></button></span>'
        + '<span class="toggle-wrap"><input type="checkbox"><span class="toggle-track"></span></span>';
      document.body.appendChild(l);
      setTimeout(() => { const c = l.control; done(!!c && c.type === 'checkbox'); l.remove(); }, 50);""")
    check("verbunden, auch ohne id", ok)
finally:
    d.quit()

print(f"\n{'ALLES GRÜN' if not fails else f'{len(fails)} FEHLER'}")
sys.exit(1 if fails else 0)
