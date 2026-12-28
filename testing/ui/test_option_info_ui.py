"""Browser-Test: Infofenster zu Optionen im Brick-Editor (Stufe 1, Martin
2026-12-18). Die Liste liefert ein nachgebildetes `nix eval` (gleicher
Prozess wie der Server), damit der Test ohne Nix-Store läuft.

Geprüft:
  1. Option an der Cursorstelle (OptionInfo.pathAt) – die Handproben aus
     Stufe 0 plus Wert-Seite, mkMerge, Liste von Untermodulen, HM-Benutzer.
  2. Erstes Öffnen des Brick-Editors: die eine Frage, „Nein“ → keine Info.
  3. Ja über den Schalter: Maus über `services.openssh.enable` → Fenster
     mit Name, Typ, Standard, Beschreibung; Esc schließt.
  4. F1 an der Cursorstelle öffnet es; Tippen schließt es.
  5. Die Frage kommt nicht noch einmal.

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

NIXOS = [
    {"name": "services.openssh.enable", "type": "boolean",
     "default": {"_type": "literalExpression", "text": "false"}, "example": None,
     "description": "Whether to enable the OpenSSH secure shell daemon, which\nallows secure remote logins."},
    {"name": "services.openssh.settings.PermitRootLogin", "type": "one of \"yes\", \"no\"",
     "default": "prohibit-password", "example": None, "description": "Whether root may log in."},
]
_real = subprocess.run
nix_calls = []
def fake_run(cmd, *a, **kw):
    if cmd and cmd[0] == "nix":
        nix_calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, json.dumps(NIXOS), "")
    return _real(cmd, *a, **kw)
optionlist.subprocess.run = fake_run

PORT = int(os.environ.get("NICO_UI_PORT", 8812))  # run_all.py gives each test its own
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
    print(("  OK   " if cond else "  FAIL ") + label + (f"  ({info})" if info else ""))
    if not cond:
        fails.append(label)

def js_async(body, *args):
    return d.execute_async_script(
        "const done = arguments[arguments.length-1];"
        f"(async () => {{ {body} }})().then(done, e => done('ERR ' + e));", *args)

SAMPLES = [
    ("flach, halber Name", "{ config, pkgs, ... }:\n{\n  services.openssh.en|\n}\n", "services.openssh.en"),
    ("verschachtelt", "{\n  services = {\n    openssh = {\n      enable = true;\n      per|\n    };\n  };\n}\n", "services.openssh.per"),
    ("Wert-Seite", "{\n  services.openssh.enable = tr|\n}\n", "services.openssh.enable"),
    ("in mkIf", "{ lib, config, ... }:\n{\n  config = lib.mkIf true {\n    networking.firew|\n  };\n}\n", "networking.firew"),
    ("let … in", "{ pkgs, ... }:\nlet x = 1; in\n{\n  boot.loader.sys|\n}\n", "boot.loader.sys"),
    ("; fehlt darüber", "{\n  networking.hostName = \"a\"\n  services.print|\n  time.timeZone = \"x\";\n}\n", "services.print"),
    ("Brick-Fragment", "services.openssh.enable = true;\nservices.openssh.settings.Perm|\n", "services.openssh.settings.Perm"),
    ("users.users.<n>", "{\n  users.users.anna = {\n    isNormalUser = true;\n    extraGr|\n  };\n}\n", "users.users.anna.extraGr"),
    ("Klammer im Kommentar", "{\n  services.openssh = { # { offen\n    ena|\n  };\n}\n", "services.openssh.ena"),
    ("mkMerge", "{ lib, ... }:\n{\n  services.x = lib.mkMerge [ {\n    enab|\n  } ];\n}\n", "services.x.enab"),
    ("Liste von Untermodulen", "{\n  swapDevices = [ {\n    devi|\n  } ];\n}\n", "swapDevices.*.devi"),
    ("Name in Anführungszeichen", "{\n  fileSystems.\"/\".fsTy|\n}\n", 'fileSystems."/".fsTy'),
]

HM_SAMPLE = "{\n  home-manager.users.anna = {\n    programs.gi|\n  };\n}\n"

try:
    d.get(f"http://127.0.0.1:{PORT}/")
    uiwait.settle(d, 4)

    print("1. Option an der Cursorstelle")
    for label, s, want in SAMPLES:
        pos = s.index("|")
        got = d.execute_script("return OptionInfo.pathAt(arguments[0], arguments[1])", s.replace("|", ""), pos)
        check(label, got and got["path"] == want and got["kind"] == "auto", got and got["path"])
    got = d.execute_script("return OptionInfo.pathAt(arguments[0], arguments[1])",
                           HM_SAMPLE.replace("|", ""), HM_SAMPLE.index("|"))
    check("HM-Benutzer: kind hm, Präfix weg", got and got["path"] == "programs.gi" and got["kind"] == "hm", got)

    # A brick with an option in it.
    r = js_async("""
      let res = await csrfFetch('/api/brick', {method:'POST', headers:{'Content-Type':'application/json'},
        body: JSON.stringify({name:'opt-brick', section:'TAIL', file:'configuration.nix'})});
      let data = await res.json(); if (data.error) return 'ERR ' + JSON.stringify(data);
      res = await csrfFetch('/api/brick/opt-brick', {method:'PATCH', headers:{'Content-Type':'application/json'},
        body: JSON.stringify({content: arguments[0], file:'configuration.nix'})});
      data = await res.json(); if (data.error) return 'ERR ' + JSON.stringify(data);
      await _refreshPreviewForFile('configuration.nix'); return 'ok';""",
        "services.openssh.enable = true;\nservices.openssh.settings.PermitRootLogin = \"no\";")
    check("Brick angelegt", r == "ok", r)
    time.sleep(1)

    def open_editor():
        wrap = d.execute_script("return document.querySelector(`.code-brix[data-brick-name='opt-brick']`)")
        if d.execute_script("return arguments[0].closest('.code-section').classList.contains('collapsed')", wrap):
            d.execute_script("arguments[0].querySelector('.code-brix-head').click()", wrap); uiwait.after(d, 1)
            wrap = d.execute_script("return document.querySelector(`.code-brix[data-brick-name='opt-brick']`)")
        d.execute_script("arguments[0].scrollIntoView({block:'center'})", wrap); time.sleep(0.3)
        pre = wrap.find_element(By.CSS_SELECTOR, "pre.code-view")
        d.execute_script("""const p = arguments[0], r = p.getBoundingClientRect();
          p.dispatchEvent(new MouseEvent('click', {bubbles: true, clientX: r.left + 40, clientY: r.top + 10}));""", pre)
        uiwait.after(d, 1)
        return wrap.find_element(By.CSS_SELECTOR, "textarea.brix-inline-textarea")

    def dialog_text():
        return d.execute_script("""const t = [...document.querySelectorAll('.overlay .dialog-title')].map(e => e.textContent);
          return t.join('|');""")

    # make_test_config marks the question as answered for all other tests;
    # this one wants it unanswered.
    d.execute_script("""return csrfFetch('/api/app/settings', {method:'PATCH', headers:{'Content-Type':'application/json'},
      body: JSON.stringify({options_asked: false, read_host_options: false})})""")
    d.execute_script("OptionInfo._reset()")
    time.sleep(0.3)

    print("\n2. Erstes Öffnen: die eine Frage")
    ta = open_editor()
    time.sleep(0.5)
    check("Frage erscheint", "Vorschläge für Optionen" in dialog_text(), dialog_text())
    d.execute_script("document.querySelector('.overlay [data-flow=\"no\"]').click()")
    time.sleep(0.5)
    st = d.execute_script("return fetch('/api/options/state').then(r => r.json())")
    check("Nein: aus, gefragt", st == {"allowed": False, "asked": True}, st)
    check("kein nix-Aufruf", nix_calls == [], len(nix_calls))

    def hover_on(ta, needle):
        """Mouse onto the middle of `needle` in the textarea."""
        return d.execute_script("""
          const ta = arguments[0], i = ta.value.indexOf(arguments[1]) + 3;
          const cs = getComputedStyle(ta), r = ta.getBoundingClientRect();
          const s = document.createElement('span'); s.style.font = cs.font; s.style.whiteSpace = 'pre';
          s.textContent = 'x'.repeat(100); document.body.appendChild(s);
          const cw = s.getBoundingClientRect().width / 100; s.remove();
          const before = ta.value.slice(0, i).split('\\n');
          const x = r.left + ta.clientLeft + parseFloat(cs.paddingLeft) + (before[before.length-1].length + 0.5) * cw - ta.scrollLeft;
          const y = r.top + ta.clientTop + parseFloat(cs.paddingTop) + (before.length - 0.5) * parseFloat(cs.lineHeight) - ta.scrollTop;
          ta.dispatchEvent(new MouseEvent('mousemove', {bubbles: true, clientX: x, clientY: y}));
          return [x, y];""", ta, needle)

    popup = lambda: d.execute_script("const p = document.querySelector('.opt-info'); return p ? p.innerText : null")
    hover_on(ta, "services.openssh.enable"); time.sleep(0.9)
    check("Nein: Maus zeigt nichts", popup() is None, popup())

    print("\n3. Ja über den Schalter, Maus über der Option")
    d.execute_script("""return csrfFetch('/api/app/settings', {method:'PATCH', headers:{'Content-Type':'application/json'},
      body: JSON.stringify({read_host_options: true})})""")
    d.execute_script("OptionInfo._reset()")
    time.sleep(0.3)
    # NiCo reacts to movement: off the text first, then onto the option.
    d.execute_script("arguments[0].dispatchEvent(new MouseEvent('mousemove', {bubbles:true, clientX:1, clientY:1}))", ta)
    hover_on(ta, "services.openssh.enable"); time.sleep(1.2)
    # Without a list nothing waits (Martin, 2026-12-18): the first touch
    # starts the build in the background and shows nothing yet.
    check("ohne Liste: noch nichts, kein Wartefenster", popup() is None and not d.execute_script("return document.querySelector('.overlay:not(.hidden) .dialog-title')"), popup())
    d.execute_script("arguments[0].dispatchEvent(new MouseEvent('mousemove', {bubbles:true, clientX:1, clientY:1}))", ta)
    hover_on(ta, "services.openssh.enable"); time.sleep(1.2)
    txt = popup() or ""
    check("Fenster erscheint", "services.openssh.enable" in txt, txt[:80])
    check("Typ und Standard", "boolean" in txt and "false" in txt and "Standard" in txt, txt[:200])
    check("Beschreibung", "OpenSSH secure shell daemon" in txt, txt[:200])
    check("nix einmal aufgerufen", len(nix_calls) == 1, len(nix_calls))
    d.execute_script("arguments[0].dispatchEvent(new KeyboardEvent('keydown', {key:'Escape', bubbles:true}))", ta)
    time.sleep(0.2)
    check("Esc schließt", popup() is None, popup())

    print("\n4. F1 an der Cursorstelle")
    d.execute_script("""const ta = arguments[0], i = ta.value.indexOf('PermitRootLogin') + 4;
      ta.focus(); ta.setSelectionRange(i, i);
      const ev = new KeyboardEvent('keydown', {key:'F1', bubbles:true, cancelable:true});
      ta.dispatchEvent(ev); window._f1Prevented = ev.defaultPrevented;""", ta)
    time.sleep(0.6)
    txt = popup() or ""
    check("F1 zeigt die Option am Cursor", "services.openssh.settings.PermitRootLogin" in txt, txt[:80])
    check("F1 öffnet nicht die Browser-Hilfe (preventDefault)", d.execute_script("return window._f1Prevented") is True)
    d.execute_script("arguments[0].dispatchEvent(new KeyboardEvent('keydown', {key:'a', bubbles:true}))", ta)
    time.sleep(0.2)
    check("Tippen schließt", popup() is None, popup())

    print("\n4b. Über einer Gruppe (VM-Test 2026-12-18)")
    d.execute_script("""const ta = arguments[0];
      ta.value = ta.value + '\\nservices.openssh = { };';
      ta.dispatchEvent(new Event('input', {bubbles: true}));
      const i = ta.value.lastIndexOf('services.openssh =') + 10;
      ta.focus(); ta.setSelectionRange(i, i);
      ta.dispatchEvent(new KeyboardEvent('keydown', {key:'F1', bubbles:true, cancelable:true}));""", ta)
    time.sleep(0.6)
    txt = popup() or ""
    check("Gruppe statt nichts", "Gruppe, enthält 2 Optionen" in txt, txt[:200])
    check("direkte Unterpunkte", "enable" in txt and "settings." in txt and "boolean" in txt, txt[:200])
    d.execute_script("arguments[0].dispatchEvent(new KeyboardEvent('keydown', {key:'Escape', bubbles:true}))", ta)
    time.sleep(0.2)

    print("\n5. Die Frage kommt nicht noch einmal")
    d.execute_script("""document.querySelectorAll('.brix-inline-edit .btn-secondary').forEach(b => b.click())""")
    time.sleep(0.5)
    d.execute_script("OptionInfo._reset()")
    open_editor(); time.sleep(0.8)
    check("keine Frage beim zweiten Öffnen", "Vorschläge für Optionen" not in dialog_text(), dialog_text())
finally:
    d.quit()

print()
if fails:
    print(f"{len(fails)} FEHLER: " + ", ".join(fails))
    sys.exit(1)
print("Alle Prüfungen bestanden.")
