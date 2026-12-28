"""Browser-Test: Die Optionsliste entsteht im Hintergrund, das Tippen wartet
nie (VM-Fund Martin, 2026-12-18: in einer Home-Manager-Datei kam pro
Buchstabe ein Wartefenster, angezeigt wurde nie etwas).

Ursache war: Solange die Liste fehlte, startete jeder Tastendruck eine eigene
Erstellung mit Wartefenster; eine gescheiterte wurde bei jedem Tastendruck
neu versucht, die Meldung kam nur einmal. Jetzt (Entscheidung Martin):
kein Wartefenster, eine Erstellung pro Liste, Meldungen unten rechts
(„wird erstellt“, „bereit“, bei Fehler einmal der Grund), kein neuer
Versuch nach einem Fehler bis zum Neuladen.

Geprüft, jeweils mit nachgebildetem, langsamem `nix eval`:
  1. HM-Datei, langsame Liste: kein Fenster, Fokus bleibt, alles Getippte
     kommt an; „wird erstellt“ und „bereit“ je einmal; nix einmal; danach
     Vorschläge.
  2. HM-Datei, Erstellung scheitert: kein Fenster, Fehlermeldung einmal,
     nix einmal, auch nach weiterem Tippen.
  3. configuration.nix, langsame Liste: dasselbe wie 1 (gemeinsamer Code).

Läuft mit der Wegwerf-Config von make_test_config.py (Profil standard).
"""
import json, os, pathlib, subprocess, sys, threading, time
ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
from nico.server import create_app
from nico import optionlist
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.chrome.service import Service
import uiwait

NIXOS = [{"name": "services.openssh.enable", "type": "boolean", "default": False}]
HM = [{"name": "programs.git.enable", "type": "boolean", "default": False},
      {"name": "home.packages", "type": "list of package", "default": []}]
MODE = {"slow": 3.0, "fail_hm": False}
calls = []
_real = subprocess.run
def fake_run(cmd, *a, **kw):
    if cmd and cmd[0] == "nix":
        hm = "home-manager" in cmd[-1]
        calls.append("hm" if hm else "nixos")
        time.sleep(MODE["slow"])
        if hm and MODE["fail_hm"]:
            return subprocess.CompletedProcess(cmd, 1, "", "error: attribute 'home-manager' missing")
        return subprocess.CompletedProcess(cmd, 0, json.dumps(HM if hm else NIXOS), "")
    return _real(cmd, *a, **kw)
optionlist.subprocess.run = fake_run

PORT = int(os.environ.get("NICO_UI_PORT", 8818))  # run_all.py gives each test its own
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

def start(path, brick):
    """Fresh page and empty server list; open `path`, insert a brick (its
    editor opens and starts the build)."""
    optionlist.clear()
    calls.clear()
    d.get(f"http://127.0.0.1:{PORT}/")
    uiwait.settle(d, 4)
    d.execute_script("""return csrfFetch('/api/app/settings', {method:'PATCH', headers:{'Content-Type':'application/json'},
      body: JSON.stringify({options_asked: true, read_host_options: true})})""")
    d.execute_script("""OptionInfo._reset();
      window._flows = 0; const of = openFlowDialog; window.openFlowDialog = (...a) => { window._flows++; return of(...a); };
      window._toasts = []; const st = showToast; window.showToast = (m, ty) => { window._toasts.push([ty, m]); return st(m, ty); };""")
    el = d.execute_script("return document.querySelector(`.tree-file[data-path='${arguments[0]}']`)", path)
    d.execute_script("arguments[0].click()", el); uiwait.after(d, 2.5)
    d.execute_script("openBrixInsert()"); time.sleep(0.3)
    d.execute_script("""document.getElementById('brix-name-input').value = arguments[0];
        document.getElementById('brix-section-select').value = 'TAIL';
        document.getElementById('brix-insert-confirm-btn').click();""", brick)
    uiwait.after(d, 1.5)
    return d.execute_script("return document.querySelector('.brix-inline-editor textarea.brix-inline-textarea')")

def type_slowly(ta, text):
    for ch in text:
        ta.send_keys(ch); time.sleep(0.1)

flows  = lambda: d.execute_script("return window._flows")
toasts = lambda: d.execute_script("return window._toasts")
items  = lambda: d.execute_script("return [...document.querySelectorAll('.opt-complete-name')].map(e => e.textContent)")
said   = lambda key: d.execute_script("return t(arguments[0])", key)

try:
    print("1. HM-Datei, langsame Liste")
    MODE.update(slow=3.0, fail_hm=False)
    ta = start("home/martin.nix", "bau-hm")
    type_slowly(ta, "programs.gi")
    check("kein Wartefenster", flows() == 0, flows())
    check("Fokus bleibt im Editor", d.execute_script("return document.activeElement === arguments[0]", ta))
    check("alles Getippte angekommen", d.execute_script("return arguments[0].value", ta).startswith("programs.gi"),
          d.execute_script("return arguments[0].value", ta))
    uiwait.after(d, 3.5)
    got = toasts()
    check("„wird erstellt“ einmal", [m for _, m in got].count(said("optInfo.building")) == 1, got)
    check("„bereit“ einmal", [m for _, m in got].count(said("optInfo.ready")) == 1, got)
    check("nix einmal", calls == ["hm"], calls)
    ta.send_keys("t"); time.sleep(0.8)
    check("danach Vorschläge", items() == ["git…"], items())

    print("\n2. HM-Datei, Erstellung scheitert")
    MODE.update(slow=1.0, fail_hm=True)
    ta = start("home/martin.nix", "bau-hm-fehler")
    type_slowly(ta, "programs.gi")
    time.sleep(1.5)
    type_slowly(ta, "t.en")
    time.sleep(1.5)
    got = toasts()
    check("kein Wartefenster", flows() == 0, flows())
    check("Fehlermeldung einmal", [ty for ty, _ in got].count("error") == 1, got)
    check("kein „bereit“", said("optInfo.ready") not in [m for _, m in got], got)
    check("nix einmal, kein neuer Versuch", calls == ["hm"], calls)

    print("\n3. configuration.nix, langsame Liste")
    MODE.update(slow=3.0, fail_hm=False)
    ta = start("configuration.nix", "bau-cfg")
    type_slowly(ta, "services.op")
    check("kein Wartefenster", flows() == 0, flows())
    time.sleep(3.5)
    check("nix einmal", calls == ["nixos"], calls)
    ta.send_keys("e"); time.sleep(0.8)
    check("danach Vorschläge", items() == ["openssh…"], items())
finally:
    d.quit()

print()
if fails:
    print(f"{len(fails)} FEHLER: " + ", ".join(fails))
    sys.exit(1)
print("Alle Prüfungen bestanden.")
