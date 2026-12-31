"""Browser-Test: Tools → „Optionen durchsuchen“ (Martin, 2026-12-31).

`nix eval` ist nachgebildet. Geprüft: Frage nach der Freigabe, Treffer je
Bereich mit Markierung der Wörter, Infofenster, Name kopieren, Sprung zum
Panel-Feld, fehlendes Home Manager, letzte Suche samt Schaltern.
"""
import json, os, pathlib, subprocess, sys, threading, time
ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
cfg = pathlib.Path(json.loads((pathlib.Path(os.environ["XDG_CONFIG_HOME"]) / "nico" / "settings.json")
                              .read_text(encoding="utf-8"))["nixos_config_dir"])
from nico import optionlist
from nico.server import create_app
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.keys import Keys
import uiwait

NIXOS = [
    {"name": "services.openssh.enable", "type": "boolean", "default": {"_type": "literalExpression", "text": "false"},
     "example": True, "description": "Whether to enable the {option}`OpenSSH` secure shell daemon."},
    {"name": "services.openssh.ports", "type": "list of 16 bit unsigned integer", "default": [22], "example": None,
     "description": "Specifies on which ports the SSH daemon listens."},
    {"name": "services.openssh.banner", "type": "null or string", "default": None, "example": None,
     "description": "Message to display to the remote user."},
    {"name": "programs.ssh.package", "type": "package", "default": None, "example": None, "description": "The package [b]used[/b]."},
    {"name": "services.fail2ban.jails", "type": "attribute set", "default": {}, "example": None,
     "description": "Jails, for example for openssh."},
    {"name": "users.users.<name>.uid", "type": "null or signed integer", "default": None, "example": None,
     "description": "The account UID."},
] + [{"name": f"many.item{i:03}", "type": "string", "default": "", "example": None, "description": "x"} for i in range(130)]
HM = [{"name": "programs.ssh.enable", "type": "boolean", "default": False, "example": None, "description": "SSH client."}]
_real_run = subprocess.run
nix = {"calls": 0, "hm": True}
def fake_run(cmd, *a, **kw):
    if not cmd or cmd[0] != "nix":
        return _real_run(cmd, *a, **kw)
    nix["calls"] += 1
    hm = "home-manager.users" in cmd[-1]
    if hm and not nix["hm"]:
        return subprocess.CompletedProcess(cmd, 1, "", "error: attribute 'home-manager' missing")
    return subprocess.CompletedProcess(cmd, 0, json.dumps(HM if hm else NIXOS), "")
optionlist.subprocess.run = fake_run

PORT = int(os.environ.get("NICO_UI_PORT", 8886))  # run_all.py gives each test its own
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

def js(code, *a): return d.execute_script(code, *a)

def open_window():
    js("SearchWin.close(); closeViewer()")
    el("misc-btn").click(); el("optsearch-btn").click()
    uiwait.settle(d, 3); time.sleep(0.3)

def search(q):
    f = el("searchwin-input"); f.clear(); f.send_keys(q, Keys.ENTER)
    for _ in range(100):
        time.sleep(0.1)
        s = el("searchwin-status").text
        if s and s != DE["optInfo.building"]: break
    time.sleep(0.3)
    return js("return [...document.querySelectorAll('#searchwin-results .searchwin-name')].map(e => e.textContent)")

def pick(name):
    js("""[...document.querySelectorAll('.searchwin-hit')].find(e =>
      e.querySelector('.searchwin-name').textContent === arguments[0]).click()""", name)
    uiwait.settle(d, 3); time.sleep(0.4)
    return el("viewer-content").text

def buttons(): return js("return [...document.querySelectorAll('#viewer-extra button')].map(b => b.textContent)")

try:
    start()
    js("""return csrfFetch('/api/options/answer', {method: 'POST', headers: {'Content-Type': 'application/json'},
       body: '{"yes": false}'})""")
    start()
    print("1. Freigabe")
    open_window()
    body = d.find_element("tag name", "body").text
    check("Frage mit eigenem Text", DE["osearch.askText"].split("\n")[0] in body)
    shot("opt_frage")
    [b for b in d.find_elements("tag name", "button") if b.text == DE["optInfo.askYes"]][0].click()
    uiwait.settle(d, 3); time.sleep(0.4)
    check("danach das Suchfenster", not js("return document.getElementById('searchwin-overlay').classList.contains('hidden')"))

    print("2. Suchen")
    r = search("openssh")
    shot("opt_treffer")
    check("Reihenfolge", r[:4] == ["services.openssh.enable", "services.openssh.banner",
                                   "services.openssh.ports", "services.fail2ban.jails"], r)
    r = search("ssh port")
    marks = js("return [...document.querySelectorAll('#searchwin-results .searchwin-name mark')].map(m => m.textContent)")
    check("zwei Wörter, einzeln markiert", r == ["services.openssh.ports"] and marks == ["ssh", "port"], (r, marks))
    r = search("ssh")
    heads = js("return [...document.querySelectorAll('.searchwin-group span:first-child')].map(e => e.textContent)")
    check("beide Bereiche", heads == ["NixOS", "Home Manager"] and "programs.ssh.enable" in r, (heads, r))
    r = search("many")
    check("abgeschnitten, mit Hinweis", len(r) == 100 and "130" in el("searchwin-status").text
          and DE["osearch.truncated"] in el("searchwin-status").text, el("searchwin-status").text)

    print("3. Option")
    search("openssh")
    text = pick("services.openssh.enable")
    shot("opt_info")
    check("Typ, Standard, Beschreibung", all(x in text for x in ("boolean", "false", "daemon")) and "{option}" not in text, text)
    check("Knöpfe", buttons() == [DE["osearch.copy"], DE["osearch.copyLine"], DE["osearch.toPanel"]], buttons())
    js("navigator.clipboard.writeText = x => { window._c = x; return Promise.resolve(); }")
    js("document.querySelector('#viewer-extra button').click()"); time.sleep(0.3)
    check("Name kopiert", js("return window._c") == "services.openssh.enable")
    js("document.querySelectorAll('#viewer-extra button')[1].click()"); time.sleep(0.3)
    check("Zeile kopiert und zu sehen", js("return window._c") == "services.openssh.enable = true;" and js("return window._c") in text, text)
    js("document.querySelectorAll('#viewer-extra button')[2].click()")
    uiwait.settle(d, 4); time.sleep(0.8)
    shot("opt_feld")
    s = js("""const s = document.querySelector('.search-spot'), r = s?.getBoundingClientRect();
      return [!!r && r.height > 0 && r.top >= 0 && r.bottom <= innerHeight, s?.textContent || '',
        ['searchwin-overlay', 'viewer-overlay'].every(i => document.getElementById(i).classList.contains('hidden'))]""")
    check("Feld im Panel markiert, Fenster zu", s[0] and "SSH" in s[1] and s[2], s)
    open_window(); search("programs.ssh.package")
    text = pick("programs.ssh.package")
    check("ohne Feld nur Kopieren", buttons() == [DE["osearch.copy"], DE["osearch.copyLine"]], buttons())
    check("fehlender Wert ist rot", js("return document.querySelector('#viewer-content .token.user-input')?.textContent") == "<user-input>")
    shot("opt_zeile")
    el("viewer-close-btn").click()

    print("3b. <user-input> im Editor und vor dem Bau")
    marks = js("""const c = document.createElement('code'); c.className = 'language-nix'; document.body.appendChild(c);
      highlightCode(c, 'a = <user-input>; # <user-input>\\nb = "x <user-input>";\\nc = [ <user-input> ];');
      const n = [...c.querySelectorAll('.token.user-input')].map(e => e.textContent + (e.closest('.string') ? '/s' : ''));
      const ok = c.textContent.length; c.remove(); return n;""")
    check("in Wert, Text und Liste, nicht im Kommentar", marks == ["<user-input>", "<user-input>/s", "<user-input>"], marks)
    js("SearchWin.close()")
    (cfg / "bestand.nix").write_text("{ ... }:\n{\n  time.timeZone = \"<user-input>\";\n}\n", encoding="utf-8")
    js("window._g = null; _validationGate([], 'switch').then(v => { window._g = v; })")
    uiwait.settle(d, 5); time.sleep(0.8)
    shot("opt_gate")
    text = el("validation-results-body").text
    check("Fund mit Datei und Zeile, Grund der Sperre", "bestand.nix" in text and "Zeile: 3" in text
          and DE["validator.gate.noticeLocked"].split("{1}")[1].strip() in text, text)
    check("kein „trotzdem“", js("return !document.getElementById('validation-gate-force')"))
    js("document.getElementById('validation-gate-cancel').click()"); time.sleep(0.3)
    check("Bau startet nicht", js("return window._g") is False)
    js("Sidebar.selectFile('bestand.nix', 'bestand.nix')"); uiwait.settle(d, 5); time.sleep(0.8)
    shot("opt_editor")
    check("offene Datei: rot", js("return [...document.querySelectorAll('.token.user-input')].some(e => e.getClientRects().length)"))

    print("4. Ohne Home Manager, letzte Suche")
    open_window(); nix["hm"] = False; optionlist.clear()
    r = search("openssh")
    check("Grund unter der Überschrift", DE["errors.ERR_OPT_NO_HM"] in el("searchwin-results").text
          and "services.openssh.enable" in r, el("searchwin-results").text[-200:])
    shot("opt_ohne_hm")
    n = nix["calls"]; search("ssh")
    check("nix nicht bei jeder Suche neu", nix["calls"] == n, (n, nix["calls"]))
    js("document.querySelector('#searchwin-options input[data-key=hm]').click()"); time.sleep(0.5)
    check("Bereich aus: Hinweis weg", DE["errors.ERR_OPT_NO_HM"] not in el("searchwin-results").text)
    start(); open_window()
    check("nach dem Neuladen noch da, samt Schalter", el("searchwin-input").get_attribute("value") == "ssh"
          and js("return [...document.querySelectorAll('#searchwin-options input')].map(c => c.checked)") == [True, False])
finally:
    d.quit()

print()
if fails:
    print(f"{len(fails)} FEHLER"); sys.exit(1)
print("ALLE PRÜFUNGEN BESTANDEN")
