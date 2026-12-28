"""Browser-Test: Vorschläge beim Tippen (Optionsinfo Stufe 2, Martin
2026-12-18) und das Fenster „Tastenkürzel“ im Hilfe-Menü. Die Liste liefert
ein nachgebildetes `nix eval` (gleicher Prozess wie der Server).

Geprüft:
  1. Was getippt wird (OptionInfo.completionAt): Präfix, Teilname, Seite,
     Zeichenkette, Kommentar, `{ … }`-Block, HM-Benutzer.
  2. Im Brick-Editor: Liste erscheint beim Tippen; Tab übernimmt den
     ersten Eintrag; Gruppe schreibt `name.` und die Liste geht weiter;
     Option schreibt `name = true;` mit markiertem Wert.
  3. Enter ohne Auswahl: neue Zeile, Liste zu; ↓ + Enter übernimmt.
  4. Esc schließt nur die Liste, der Editor bleibt offen.
  5. Stehen `=` schon da: nur der Name; Wert in Anführungszeichen: innen
     markiert; im `{ … }`-Block Optionen darunter.
  6. F1 bei offener Liste: Infofenster statt Liste, nie beides.
  7. Nur Wortanfang; Wortmitte erst ab drei Zeichen (VM-Test 2026-12-18).
  8. Tab ohne Liste rückt ein (mehrere Zeilen: jede), Esc + Tab verlässt
     den Editor (WCAG 2.1.2, keine Tastaturfalle).
  8b. VM-Test 2026-12-19: Tab bei markiertem eingesetztem Wert übernimmt
     ihn und springt hinter das `;` (vorher ersetzte Tab ihn durch zwei
     Leerzeichen); eine Markierung in einer Zeile rückt die Zeile ein statt
     sie zu löschen; Strg+Leertaste zeigt die Liste ohne Tippen. Neuer
     Brick: leer, Hinweis nur als Platzhalter.
  9. Ausgeschaltet: keine Liste.
 10. Tastenkürzel: Menüeintrag unter „Hilfe“, drei offene Rubriken, die
     sich einklappen lassen (auch nach dem Verwaltungsbereich wieder offen),
     Schließen-Knopf.

Läuft mit der Wegwerf-Config von make_test_config.py (Profil standard).
"""
import json, os, pathlib, subprocess, sys, threading, time
ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
from nico.server import create_app
from nico import optionlist
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.chrome.service import Service
import uiwait

NIXOS = [
    {"name": "services.openssh.enable", "type": "boolean",
     "default": {"_type": "literalExpression", "text": "false"}, "example": None, "description": "ssh"},
    {"name": "services.openssh.ports", "type": "list of 16 bit unsigned integer", "default": [22],
     "example": None, "description": "ports"},
    {"name": "services.openssh.settings.PermitRootLogin", "type": "one of \"yes\", \"no\"",
     "default": "prohibit-password", "example": None, "description": "root"},
    {"name": "services.openvpn.servers", "type": "attribute set", "default": {}, "example": None,
     "description": "vpn"},
    {"name": "services.printing.enable", "type": "boolean", "default": False, "example": None,
     "description": "cups"},
]
_real = subprocess.run
def fake_run(cmd, *a, **kw):
    if cmd and cmd[0] == "nix":
        return subprocess.CompletedProcess(cmd, 0, json.dumps(NIXOS), "")
    return _real(cmd, *a, **kw)
optionlist.subprocess.run = fake_run

PORT = int(os.environ.get("NICO_UI_PORT", 8816))  # run_all.py gives each test its own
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

def js_async(body, *args):
    return d.execute_async_script(
        "const done = arguments[arguments.length-1];"
        f"(async () => {{ {body} }})().then(done, e => done('ERR ' + e));", *args)

SAMPLES = [
    ("Punkt getippt", "services.|", {"prefix": "services", "partial": ""}),
    ("Teilname", "  services.open|", {"prefix": "services", "partial": "open"}),
    ("oberste Ebene", "{\n  serv|\n}", {"prefix": "", "partial": "serv"}),
    ("im Block", "{\n  services.openssh = {\n    po|\n  };\n}", {"prefix": "services.openssh", "partial": "po"}),
    ("Block + Punkt", "{\n  services = {\n    openssh.set|\n  };\n}", {"prefix": "services.openssh", "partial": "set"}),
    ("config. weg", "config.services.op|", {"prefix": "services", "partial": "op"}),
    ("Wert-Seite: nichts", "services.openssh.enable = tr|", None),
    ("in Zeichenkette: nichts", 'x = "services.op|";', None),
    ("Kommentar: nichts", "# services.op|", None),
    ("mitten im Namen: nichts", "services.op|enssh", None),
    ("nur Leerzeichen: nichts", "  |", None),
]
HM = ("{\n  home-manager.users.anna = {\n    programs.gi|\n  };\n}", {"prefix": "programs", "partial": "gi", "kind": "hm"})

try:
    d.get(f"http://127.0.0.1:{PORT}/")
    uiwait.settle(d, 4)

    print("1. Was getippt wird")
    for label, s, want in SAMPLES:
        got = d.execute_script("return OptionInfo.completionAt(arguments[0], arguments[1])",
                               s.replace("|", ""), s.index("|"))
        ok = got is None if want is None else (got is not None and all(got[k] == v for k, v in want.items()))
        check(label, ok, got)
    got = d.execute_script("return OptionInfo.completionAt(arguments[0], arguments[1])",
                           HM[0].replace("|", ""), HM[0].index("|"))
    check("HM-Benutzer", got and all(got[k] == v for k, v in HM[1].items()), got)

    d.execute_script("""return csrfFetch('/api/app/settings', {method:'PATCH', headers:{'Content-Type':'application/json'},
      body: JSON.stringify({options_asked: true, read_host_options: true})})""")
    d.execute_script("OptionInfo._reset()")
    r = js_async("""
      let res = await csrfFetch('/api/brick', {method:'POST', headers:{'Content-Type':'application/json'},
        body: JSON.stringify({name:'tipp-brick', section:'TAIL', file:'configuration.nix'})});
      let data = await res.json(); if (data.error) return 'ERR ' + JSON.stringify(data);
      await _refreshPreviewForFile('configuration.nix'); return 'ok';""")
    check("Brick angelegt", r == "ok", r)
    time.sleep(1)
    wrap = d.execute_script("return [...document.querySelectorAll(`.code-brix[data-brick-name='tipp-brick']`)].find(e => e.offsetParent)")
    if d.execute_script("return arguments[0].closest('.code-section').classList.contains('collapsed')", wrap):
        d.execute_script("arguments[0].querySelector('.code-brix-head').click()", wrap); uiwait.after(d, 1)
    d.execute_script("arguments[0].scrollIntoView({block:'center'}); arguments[0].querySelector('.brix-editable').click()", wrap)
    uiwait.after(d, 1)
    ta = wrap.find_element(By.CSS_SELECTOR, "textarea.brix-inline-textarea")
    # Martin, 2026-12-19: the hint in a new brick is a placeholder, no text.
    check("neuer Brick: leer", d.execute_script("return arguments[0].value", ta) == "",
          repr(d.execute_script("return arguments[0].value", ta)))
    check("neuer Brick: Hinweis als Platzhalter", ta.get_attribute("placeholder") == "# Nix-Code hier eingeben",
          ta.get_attribute("placeholder"))
    ph = d.execute_script("return getComputedStyle(arguments[0], '::placeholder').color", ta)
    check("Platzhalter sichtbar (nicht durchsichtig)", ph and "rgba(0, 0, 0, 0)" not in ph and ph != "transparent", ph)

    def reset(text=""):
        d.execute_script("OptionInfo.closeList(); OptionInfo.hide(); arguments[0].value = arguments[1];"
                         "arguments[0].focus(); arguments[0].setSelectionRange(arguments[1].length, arguments[1].length);",
                         ta, text)
    def items(wait=2.0):
        time.sleep(0.4)                 # the list follows typing after ~120 ms
        end = time.time() + wait
        while time.time() < end:
            got = d.execute_script("return [...document.querySelectorAll('.opt-complete-item .opt-complete-name')].map(e => e.textContent)")
            if got:
                return got
            time.sleep(0.1)
        return []
    no_list = lambda: d.execute_script("return !document.querySelector('.opt-complete')")
    val = lambda: d.execute_script("return arguments[0].value", ta)
    selected = lambda: d.execute_script("return arguments[0].value.slice(arguments[0].selectionStart, arguments[0].selectionEnd)", ta)

    print("\n2. Tippen, Tab")
    reset()
    ta.send_keys("services.op")
    got = items()
    check("Liste: openssh…, openvpn…", got == ["openssh…", "openvpn…"], got)
    ta.send_keys(Keys.TAB); time.sleep(0.2)
    check("Tab: Gruppe → services.openssh.", val() == "services.openssh.", val())
    got = items()
    check("Liste geht weiter: enable, ports, settings…", got == ["enable", "ports", "settings…"], got)
    ta.send_keys("en"); time.sleep(0.1)
    got = items()
    check("en: nur enable", got == ["enable"], got)
    ta.send_keys(Keys.TAB); time.sleep(0.2)
    check("Option → enable = true;", val() == "services.openssh.enable = true;", val())
    check("true markiert", selected() == "true", selected())
    check("Liste zu", no_list())
    ta.send_keys("false"); time.sleep(0.2)
    check("Tippen ersetzt den Wert", val() == "services.openssh.enable = false;", val())

    print("\n3. Enter")
    reset("x = 1;\n")
    ta.send_keys("services.pri"); items()
    ta.send_keys(Keys.ENTER); time.sleep(0.3)
    check("Enter ohne Auswahl: neue Zeile", val() == "x = 1;\nservices.pri\n", repr(val()))
    check("Liste zu", no_list())
    reset()
    ta.send_keys("services.op"); items()
    ta.send_keys(Keys.ARROW_DOWN, Keys.ARROW_DOWN, Keys.ENTER); time.sleep(0.2)
    check("↓↓ + Enter: zweiter Eintrag", val() == "services.openvpn.", val())

    print("\n4. Esc")
    reset()
    ta.send_keys("services.op"); items()
    ta.send_keys(Keys.ESCAPE); time.sleep(0.2)
    check("Liste zu", no_list())
    check("Editor offen", d.execute_script("return !!arguments[0].querySelector('.brix-inline-editor')", wrap))

    print("\n5. Kein Doppel, Anführungszeichen, Block")
    reset("services.openssh.en = false;")
    d.execute_script("arguments[0].setSelectionRange(19, 19)", ta)   # after "en"
    ta.send_keys("a")
    check("Liste vor dem = offen", items() == ["enable"], items(0.1))
    ta.send_keys(Keys.TAB); time.sleep(0.2)
    check("= folgt: nur der Name", val() == "services.openssh.enable = false;", val())
    reset("services.openssh.settings = {\n  ")
    ta.send_keys("Per"); items()
    ta.send_keys(Keys.TAB); time.sleep(0.2)
    check("Block: PermitRootLogin mit Vorgabe", val().endswith('PermitRootLogin = "prohibit-password";'), val())
    check("innen markiert", selected() == "prohibit-password", selected())
    reset("services.openssh.")
    ta.send_keys("po"); items()
    ta.send_keys(Keys.TAB); time.sleep(0.2)
    check("Liste als Wert: [22]", val() == "services.openssh.ports = [22];", val())

    print("\n6. Nie beides")
    reset()
    ta.send_keys("services.openssh.enable")
    check("Liste offen", items() == ["enable"], items(0.1))
    ta.send_keys(Keys.F1); time.sleep(0.8)
    check("F1: Infofenster offen", d.execute_script("return !!document.querySelector('.opt-info')"))
    check("F1: Liste zu", no_list())

    print("\n7. Wortanfang, Wortmitte ab drei Zeichen")
    reset()
    ta.send_keys("services.pn")
    check("pn: nichts (openvpn nur in der Mitte)", items(1.0) == [], items(0.1))
    reset()
    ta.send_keys("services.vpn")
    check("vpn: openvpn (kein Treffer am Anfang)", items() == ["openvpn…"], items(0.1))
    reset()
    ta.send_keys("services.p")
    check("p: nur printing, nicht openssh", items() == ["printing…"], items(0.1))

    print("\n8. Tab ohne Liste, Esc + Tab")
    reset()
    ta.send_keys(Keys.TAB); time.sleep(0.2)
    check("Tab: zwei Leerzeichen", val() == "  ", repr(val()))
    check("Fokus bleibt im Editor", d.execute_script("return document.activeElement === arguments[0]", ta))
    reset("a = 1;\n\nb = 2;\n")
    d.execute_script("arguments[0].setSelectionRange(0, arguments[0].value.length)", ta)
    ta.send_keys(Keys.TAB); time.sleep(0.2)
    check("Auswahl: jede Zeile eingerückt, leere nicht", val() == "  a = 1;\n\n  b = 2;\n", repr(val()))
    check("Auswahl bleibt", selected() == "  a = 1;\n\n  b = 2;", repr(selected()))
    d.execute_script("document.execCommand('undo')"); time.sleep(0.2)
    check("Rückgängig geht", val() == "a = 1;\n\nb = 2;\n", repr(val()))
    reset("x")
    ta.send_keys(Keys.ESCAPE, Keys.TAB); time.sleep(0.2)
    check("Esc + Tab: Fokus verlässt den Editor", d.execute_script("return document.activeElement !== arguments[0]", ta))
    check("Esc + Tab: nichts eingefügt", val() == "x", repr(val()))
    check("Editor bleibt offen", d.execute_script("return !!arguments[0].querySelector('.brix-inline-editor')", wrap))
    reset()
    ta.send_keys(Keys.ESCAPE, "a", Keys.TAB); time.sleep(0.2)
    check("Esc, Taste, Tab: wieder Einrücken", val() == "a  " and d.execute_script("return document.activeElement === arguments[0]", ta), repr(val()))

    print("\n8b. Tab nach dem Einsetzen, Markierung, Strg+Leertaste")
    caret = lambda: d.execute_script("return [arguments[0].selectionStart, arguments[0].selectionEnd]", ta)
    reset()
    ta.send_keys("services.openssh.en"); items()
    ta.send_keys(Keys.TAB); time.sleep(0.2)
    check("true markiert", selected() == "true", selected())
    ta.send_keys(Keys.TAB); time.sleep(0.2)
    check("Tab: Wert bleibt", val() == "services.openssh.enable = true;", repr(val()))
    check("Tab: Cursor hinter dem ;", caret() == [len(val())] * 2, caret())
    ta.send_keys(Keys.TAB); time.sleep(0.2)
    check("danach wieder Einrücken", val() == "services.openssh.enable = true;  ", repr(val()))
    reset("services.openssh.settings = {\n  ")
    ta.send_keys("Per"); items()
    ta.send_keys(Keys.TAB); time.sleep(0.2)
    ta.send_keys(Keys.TAB); time.sleep(0.2)
    check("Zeichenkette: Wert bleibt", val().endswith('PermitRootLogin = "prohibit-password";'), val())
    check("Zeichenkette: Cursor hinter dem ;", caret() == [len(val())] * 2, caret())
    reset()
    ta.send_keys("services.openssh.en"); items()
    ta.send_keys(Keys.TAB); time.sleep(0.2)
    ta.send_keys(Keys.ESCAPE, Keys.TAB); time.sleep(0.2)
    check("Wert markiert, Esc + Tab: verlässt den Editor",
          d.execute_script("return document.activeElement !== arguments[0]", ta) and val() == "services.openssh.enable = true;", repr(val()))
    reset("  a = 1;")
    d.execute_script("arguments[0].setSelectionRange(6, 7)", ta)
    ta.send_keys(Keys.TAB); time.sleep(0.2)
    check("Markierung in einer Zeile: Zeile rückt ein", val() == "    a = 1;", repr(val()))
    check("Markierung bleibt auf 1", selected() == "1", repr(selected()))
    reset("services.openssh.")
    ta.send_keys(Keys.CONTROL, " ")
    got = items()
    check("Strg+Leertaste hinter services.openssh.", got == ["enable", "ports", "settings…"], got)
    check("Strg+Leertaste fügt nichts ein", val() == "services.openssh.", repr(val()))
    reset("")
    ta.send_keys(Keys.CONTROL, " ")
    got = items()
    check("Strg+Leertaste in leerer Zeile: services…", "services…" in got, got)
    reset("services.openssh.enable = ")
    ta.send_keys(Keys.CONTROL, " ")
    check("Strg+Leertaste auf der Wertseite: keine Liste", items(1.0) == [], items(0.1))

    print("\n9. Ausgeschaltet")
    d.execute_script("""return csrfFetch('/api/app/settings', {method:'PATCH', headers:{'Content-Type':'application/json'},
      body: JSON.stringify({read_host_options: false})})""")
    d.execute_script("OptionInfo._reset()")
    reset()
    ta.send_keys("services.op")
    check("keine Liste", items(1.0) == [])

    print("\n10. Tastenkürzel")
    d.execute_script("document.querySelectorAll('.brix-inline-editor .btn-secondary').forEach(b => b.click())")
    menu = d.execute_script("return [...document.querySelectorAll('#help-dropdown button')].map(b => b.id)")
    check("Eintrag direkt unter „Hilfe“", menu[:2] == ["help-docs-btn", "help-keys-btn"], menu)
    d.execute_script("document.getElementById('help-btn').click()"); time.sleep(0.2)
    d.execute_script("document.getElementById('help-keys-btn').click()"); time.sleep(0.3)
    shown = d.execute_script("return !document.getElementById('keys-overlay').classList.contains('hidden')")
    check("Fenster offen", shown)
    heads = d.execute_script("return [...document.querySelectorAll('#keys-overlay .settings-group-toggle')].map(h => h.textContent.trim())")
    check("drei Rubriken", heads == ["Überall", "Textmodus und Brick-Editor", "Bei offener Vorschlagsliste"], heads)
    rows = d.execute_script("return [...document.querySelectorAll('#keys-overlay tr')].map(r => r.innerText.trim())")
    check("13 Zeilen, alle sichtbar und mit Text", len(rows) == 13 and all("\t" in r and r.split("\t")[1].strip() for r in rows), rows)
    check("Strg auf Deutsch", rows and rows[0].startswith("Strg+F"), rows[:1])
    check("Esc, dann Tab", "Esc, dann Tab\tEditor verlassen" in rows, rows)
    check("Strg+Leertaste", any(r.startswith("Strg+Leertaste\tVorschläge") for r in rows), rows)
    d.execute_script("document.querySelector('#keys-overlay .settings-group-toggle').click()"); time.sleep(0.2)
    check("Rubrik klappt ein", d.execute_script("return document.querySelector('#keys-overlay .settings-group').classList.contains('collapsed')"))
    d.execute_script("document.getElementById('keys-close-btn').click(); openAdmin()"); time.sleep(0.5)
    d.execute_script("closeAdmin ? closeAdmin() : null; document.getElementById('help-keys-btn').click()"); time.sleep(0.3)
    shut = d.execute_script("return [...document.querySelectorAll('#keys-overlay .settings-group')].filter(g => g.classList.contains('collapsed')).length")
    check("nach dem Verwaltungsbereich wieder alle offen", shut == 0, shut)
    d.execute_script("document.getElementById('keys-close-btn').click()"); time.sleep(0.2)
    check("Schließen", d.execute_script("return document.getElementById('keys-overlay').classList.contains('hidden')"))
finally:
    d.quit()

print()
if fails:
    print(f"{len(fails)} FEHLER: " + ", ".join(fails))
    sys.exit(1)
print("Alle Prüfungen bestanden.")
