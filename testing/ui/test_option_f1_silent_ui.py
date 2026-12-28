"""Browser-Test: F1 bleibt nie stumm (Laptop-Test Martin, 2026-12-28).

Fund: Auf dem Laptop zeigte F1 im Textmodus an keiner Stelle etwas, alle
Freigaben waren an. Ursache: Scheitert das Erstellen der Optionsliste, sagt
NiCo den Grund einmal unten rechts, beim Öffnen des Editors; danach blieb
F1 bis zum Neuladen ohne jede Rückmeldung. Ebenso still war F1 bei
ausgeschalteter Freigabe und während die Liste entsteht.

Geprüft, mit nachgebildetem `nix eval`:
  1. Erstellung scheitert: F1 zeigt den Grund im Fenster; das nächste F1
     versucht es neu (nix zweimal).
  2. Erstellung scheitert: die Maus allein bleibt still (kein Fenster).
  3. Liste entsteht noch: F1 sagt „wird erstellt“.
  4. Freigabe aus: F1 stellt die eine Frage; „Ja“ schaltet die Freigabe
     ein.
  5. Gegenprobe: mit fertiger Liste zeigt F1 die Option wie bisher.

Läuft mit der Wegwerf-Config von make_test_config.py (Profil standard).
"""
import json, os, pathlib, subprocess, sys, threading, time
ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
from nico.server import create_app
from nico import config_manager, optionlist
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
import uiwait

NIXOS = [{"name": "services.openssh.enable", "type": "boolean", "default": False}]
MODE = {"slow": 0.2, "fail": False}
calls = []
_real = subprocess.run
def fake_run(cmd, *a, **kw):
    if cmd and cmd[0] == "nix":
        calls.append("nix")
        time.sleep(MODE["slow"])
        if MODE["fail"]:
            return subprocess.CompletedProcess(cmd, 1, "", "error: attribute 'nixosConfigurations' missing")
        return subprocess.CompletedProcess(cmd, 0, json.dumps(NIXOS), "")
    return _real(cmd, *a, **kw)
optionlist.subprocess.run = fake_run

PORT = int(os.environ.get("NICO_UI_PORT", 8881))  # run_all.py gives each test its own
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
def check(label, cond, info=""):
    print(("  OK   " if cond else "  FAIL ") + label + ("" if cond else f"  ({info})"))
    if not cond:
        fails.append(label)

LINE = "services.openssh.enable = true;"
_n = [0]

def start(allowed=True):
    """Fresh page and empty server list; open a brick editor with LINE,
    caret on `openssh`. With the release the editor starts the build."""
    optionlist.clear()
    calls.clear()
    config_manager.save_app_settings({"options_asked": True, "read_host_options": allowed})
    d.get(f"http://127.0.0.1:{PORT}/")
    uiwait.settle(d, 4)
    d.execute_script("""OptionInfo._reset();
      window._flows = 0; const of = openFlowDialog; window.openFlowDialog = (...a) => { window._flows++; return of(...a); };""")
    el = d.execute_script("return document.querySelector(`.tree-file[data-path='configuration.nix']`)")
    d.execute_script("arguments[0].click()", el); uiwait.after(d, 2.5)
    d.execute_script("openBrixInsert()"); time.sleep(0.3)
    _n[0] += 1
    d.execute_script("""document.getElementById('brix-name-input').value = arguments[0];
        document.getElementById('brix-section-select').value = 'TAIL';
        document.getElementById('brix-insert-confirm-btn').click();""", f"hilfe-{'abcdefg'[_n[0]]}")
    uiwait.after(d, 1.5)
    ta = d.execute_script("return document.querySelector('.brix-inline-editor textarea.brix-inline-textarea')")
    d.execute_script("""const ta = arguments[0], s = arguments[1];
      ta.focus(); ta.value = s; ta.dispatchEvent(new Event('input', {bubbles:true}));
      const p = s.indexOf('openssh') + 2; ta.setSelectionRange(p, p);""", ta, LINE)
    return ta

def f1(ta):
    d.execute_script("""arguments[0].focus();
      arguments[0].dispatchEvent(new KeyboardEvent('keydown', {key:'F1', bubbles:true, cancelable:true}));""", ta)
    time.sleep(0.8)

pop  = lambda: d.execute_script("return document.querySelector('.opt-info')?.textContent || ''")
said = lambda key, *a: d.execute_script("return t(...arguments)", key, *a)
flows = lambda: d.execute_script("return window._flows")

try:
    print("1. Erstellung scheitert: F1 sagt den Grund, nächstes F1 versucht neu")
    MODE.update(slow=0.2, fail=True)
    ta = start()
    time.sleep(1.5)                             # the build at opening has failed
    check("Erstellung beim Öffnen einmal", calls == ["nix"], calls)
    f1(ta)
    txt = pop()
    check("F1 zeigt ein Fenster", bool(txt), txt)
    check("… mit dem Grund (ERR_OPT_EVAL)", said("errors.ERR_OPT_EVAL", "")[:20] in txt, txt[:120])
    d.execute_script("arguments[0].dispatchEvent(new KeyboardEvent('keydown', {key:'Escape', bubbles:true, cancelable:true}))", ta)
    MODE.update(fail=False)
    f1(ta)                                      # stale → builds again
    time.sleep(1.0)
    check("nächstes F1 erstellt neu", calls == ["nix", "nix"], calls)
    f1(ta)
    check("danach die Option", "services.openssh.enable" in pop(), pop()[:80])

    print("\n2. Erstellung scheitert: Maus allein bleibt still")
    MODE.update(slow=0.2, fail=True)
    ta = start()
    time.sleep(1.5)
    d.execute_script("""const ta = arguments[0], r = ta.getBoundingClientRect();
      ta.dispatchEvent(new MouseEvent('mousemove', {bubbles:true, clientX: r.left + 60, clientY: r.top + 10}));""", ta)
    uiwait.after(d, 1.5)
    check("kein Fenster beim Ruhen der Maus", pop() == "", pop())

    print("\n3. Liste entsteht noch: F1 sagt es")
    MODE.update(slow=4.0, fail=False)
    ta = start(allowed=False)                   # no build at opening
    d.execute_script("""return csrfFetch('/api/app/settings', {method:'PATCH', headers:{'Content-Type':'application/json'},
      body: JSON.stringify({read_host_options: true})})""")
    d.execute_script("OptionInfo._reset()")
    f1(ta)
    check("F1 zeigt „wird erstellt“", said("optInfo.building") in pop(), pop())
    time.sleep(4.5)

    print("\n4. Freigabe aus: F1 stellt die Frage")
    MODE.update(slow=0.2, fail=False)
    ta = start(allowed=False)
    f1(ta)
    check("Frage erscheint", flows() == 1, flows())
    d.execute_script("""[...document.querySelectorAll('.overlay:not(.hidden) button')]
      .find(b => b.textContent.trim() === t('optInfo.askYes'))?.click()""")
    uiwait.after(d, 1.5)
    check("„Ja“ schaltet die Freigabe ein",
          config_manager.get_app_settings().get("read_host_options") is True,
          config_manager.get_app_settings().get("read_host_options"))

    print("\n5. Gegenprobe: fertige Liste")
    MODE.update(slow=0.2, fail=False)
    ta = start()
    time.sleep(1.5)
    f1(ta)
    check("F1 zeigt die Option", "services.openssh.enable" in pop(), pop()[:80])
    check("keine Frage", flows() == 0, flows())
finally:
    d.quit()

print()
if fails:
    print(f"{len(fails)} FEHLER: " + ", ".join(fails))
    sys.exit(1)
print("Alle Prüfungen bestanden.")
