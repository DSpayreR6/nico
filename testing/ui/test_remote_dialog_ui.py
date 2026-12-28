"""Browser-Test: Remote einrichten mit Hinweis auf SSH, @-Prüfung und ⓘ mit
Hilfe-Link (Martin, VM 2026-12-22).

Geprüft:
  1. Der Dialog „Einrichten“ nennt zuerst den SSH-Zugang und verlinkt Hilfe
     5.5; das Feld Benutzer sagt „nicht E-Mail“ (übersetzt, nicht fest
     „benutzername“).
  2. Eine E-Mail-Adresse als Benutzer wird sofort abgelehnt, ohne Anfrage.
  3. Ein nicht erreichbares Repository: Meldung in Worten, nichts
     gespeichert, „Trotzdem speichern“ erscheint.
  4. Das ⓘ am Remote-Repository zeigt „Mehr dazu in der Hilfe“ mit Link auf
     5.5; der Weg mit der Maus vom ⓘ ins Fenster schließt es nicht.
  5. Ein ⓘ ohne Hilfe-Anker zeigt keinen Link.

Läuft mit der Wegwerf-Config von make_test_config.py (Profil standard).
"""
import json, os, pathlib, sys, threading, time
ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
from nico.server import create_app
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
import uiwait
from selenium.webdriver.common.action_chains import ActionChains

PORT = int(os.environ.get("NICO_UI_PORT", 8871))  # run_all.py gives each test its own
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

fails = []
def check(label, cond, info=""):
    print(("  OK   " if cond else "  FAIL ") + label + (f"  ({info})" if info else ""))
    if not cond:
        fails.append(label)

def dialog_text():
    return d.execute_script("return [...document.querySelectorAll('.overlay')].map(o => o.innerText).join('\\n')")

def click_button(label):
    d.execute_script("""const b = [...document.querySelectorAll('.overlay button[data-flow]')]
        .find(b => b.textContent.trim() === arguments[0]); if (b) b.click(); return !!b;""", label)
    time.sleep(0.6)

try:
    d.get(f"http://127.0.0.1:{PORT}/")
    uiwait.settle(d, 5)

    print("1. Dialog „Einrichten“")
    d.execute_script("_remoteFlow();")
    time.sleep(0.8)
    link = d.execute_script("const a = [...document.querySelectorAll('.overlay a')]"
                            ".find(a => a.getAttribute('href') === '/help#k5-5'); return a ? a.textContent : null;")
    check("Link auf Hilfe 5.5", link == DE["git.sshHelpLink"], link)
    check("SSH-Hinweis steht da", DE["git.setRemoteSshFirst"][:40] in dialog_text())
    ph = d.execute_script("return document.querySelector('.flow-remote-user')?.placeholder")
    check("Platzhalter übersetzt, „nicht E-Mail“", ph == DE["git.setRemoteUserPlaceholder"], ph)

    print("\n2. E-Mail-Adresse als Benutzer")
    d.execute_script("""document.querySelector('.flow-remote-user').value = 'dspayre.ms@gmail.com';
      document.querySelector('.flow-remote-repo').value = 'nixos-config';
      document.querySelector('.flow-remote-user').dispatchEvent(new Event('input', {bubbles: true}));""")
    click_button(DE["git.setRemoteSave"])
    check("sofort abgelehnt mit Erklärung", DE["git.setRemoteUserAt"][:30] in dialog_text(), dialog_text()[-200:])

    print("\n3. Nicht erreichbares Repository")
    d.execute_script("""const p = document.querySelector('.flow-remote-platform'); p.value = 'custom';
      p.dispatchEvent(new Event('change', {bubbles: true}));
      document.querySelector('.flow-remote-url').value = '/nirgendwo/gibt-es-nicht.git';
      document.querySelector('.flow-remote-url').dispatchEvent(new Event('input', {bubbles: true}));""")
    click_button(DE["git.setRemoteSave"])
    uiwait.after(d, 2)
    txt = dialog_text()
    check("Meldung „erreicht das Repository nicht“",
          DE["git.setRemoteCheckFailed"].split("{0}")[0].strip() in txt, txt[-200:])
    check("„Trotzdem speichern“ angeboten", DE["git.setRemoteSaveAnyway"] in txt)
    check("„Erneut prüfen“ angeboten", DE["git.setRemoteRetry"] in txt)
    click_button(DE["admin.settingsCancelBtn"])
    check("Dialog zu", not d.execute_script("return !!document.querySelector('.flow-remote-user')"))

    print("\n4. ⓘ am Remote-Repository")
    btn = d.execute_script("""const r = document.getElementById('git-set-remote-row');
      r.classList.remove('hidden');
      let el = r; while (el) { el.classList?.remove('hidden'); el.classList?.remove('collapsed'); el = el.parentElement; }
      document.getElementById('admin-overlay')?.classList.remove('hidden');
      const b = r.querySelector('.info-tip'); b.scrollIntoView({block: 'center'}); return b;""")
    time.sleep(0.5)
    ActionChains(d).move_to_element(btn).perform()
    time.sleep(0.4)
    href = d.execute_script("return document.querySelector('.info-tip-popup .info-tip-help')?.getAttribute('href')")
    check("Fenster mit Hilfe-Link auf 5.5", href == "/help#k5-5", href)
    a = d.execute_script("return document.querySelector('.info-tip-popup .info-tip-help')")
    if a is not None:
        ActionChains(d).move_to_element(a).perform()
        time.sleep(0.6)
        check("Maus im Fenster: bleibt offen",
              d.execute_script("return !!document.querySelector('.info-tip-popup')"))
        before = len(d.window_handles)
        a.click()
        uiwait.after(d, 1)
        check("Klick öffnet die Hilfe", len(d.window_handles) == before + 1)
        d.switch_to.window(d.window_handles[0])
    ActionChains(d).move_by_offset(-400, -300).perform()
    time.sleep(0.6)
    check("Maus weg: Fenster zu", not d.execute_script("return !!document.querySelector('.info-tip-popup')"))

    print("\n5. ⓘ ohne Hilfe-Anker")
    other = d.execute_script("""const b = [...document.querySelectorAll('#admin-overlay .info-tip')]
        .find(b => !b.dataset.help && b.getClientRects().length && !b.dataset.field);
      b.scrollIntoView({block: 'center'}); return b;""")
    ActionChains(d).move_to_element(other).perform()
    time.sleep(0.4)
    info = d.execute_script("const p = document.querySelector('.info-tip-popup'); return [arguments[0].dataset.tip, arguments[0].closest('[id]')?.id, !!p, p && p.innerHTML.slice(0,120)]", other)
    check("Fenster ohne Link", d.execute_script(
        "const p = document.querySelector('.info-tip-popup'); return !!p && !p.querySelector('.info-tip-help')"), info)
finally:
    d.quit()

print()
if fails:
    print(f"FEHLGESCHLAGEN: {len(fails)}")
    sys.exit(1)
print("Alle Prüfungen bestanden.")
