"""Browser-Test: ⓘ an den Panel-Feldern mit dem NixOS-Infofenster (Martin,
2026-12-19: „was spricht dagegen, das beim Panelmodus auch mit einzubauen“).
Die Optionsliste liefert ein nachgebildetes `nix eval` (gleicher Prozess wie
der Server).

Geprüft:
  1. Jedes Feld aus static/data/field_options.json, das es im Panel gibt,
     hat genau ein ⓘ; die drei mit eigener Erklärung kein zweites.
  2. Sprachwechsel: Beschriftung übersetzt, ⓘ bleibt (das data-i18n der
     Beschriftung wanderte dafür in ein eigenes span).
  3. Ohne Freigabe: Optionsname und Hinweis auf die Freigabe, keine Frage.
  4. Mit Freigabe: Name, Typ, Beschreibung wie im Textmodus.
  5. Kernel: eigene Erklärung oben, darunter die NixOS-Option.
  6. Auswahl: Option je nach gewähltem Wert; „keine“ → Hinweis.
  7. Unbekannte Option: Hinweis; Klick aufs ⓘ schaltet den Schalter nicht.

Läuft mit der Wegwerf-Config von make_test_config.py (Profil standard).
"""
import json, os, pathlib, subprocess, sys, threading, time
ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
from nico.server import create_app
from nico import optionlist
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
import uiwait

NIXOS = [
    {"name": "time.timeZone", "type": "null or string without spaces", "default": None,
     "example": "\"America/New_York\"", "description": "The time zone used when displaying times and dates."},
    {"name": "boot.kernelPackages", "type": "raw value", "default": None, "example": None,
     "description": "This option allows you to override the Linux kernel used by NixOS."},
    {"name": "services.desktopManager.plasma6.enable", "type": "boolean", "default": None,
     "example": None, "description": "Enable the Plasma 6 (KDE 6) desktop environment."},
    {"name": "services.openssh.enable", "type": "boolean", "default": None, "example": None,
     "description": "Whether to enable the OpenSSH secure shell daemon."},
]
_real = subprocess.run
def fake_run(cmd, *a, **kw):
    if cmd and cmd[0] == "nix":
        return subprocess.CompletedProcess(cmd, 0, json.dumps(NIXOS), "")
    return _real(cmd, *a, **kw)
optionlist.subprocess.run = fake_run

PORT = int(os.environ.get("NICO_UI_PORT", 8819))  # run_all.py gives each test its own
app = create_app()
threading.Thread(target=lambda: app.run(port=PORT, threaded=True), daemon=True).start()
uiwait.wait_port(PORT)

opts = webdriver.ChromeOptions()
for f in ("--headless=new", "--no-sandbox", "--disable-dev-shm-usage", "--window-size=1400,900"):
    opts.add_argument(f)
opts.binary_location = os.environ["CHROME_BIN"]
d = webdriver.Chrome(service=Service(os.environ["CHROMEDRIVER"]), options=opts)
uiwait.install(d)

fails = []
def check(label, cond, info=""):
    print(("  OK   " if cond else "  FAIL ") + label + (f"  ({info})" if info else ""))
    if not cond:
        fails.append(label)

MAP = json.loads((ROOT / "nico" / "static" / "data" / "field_options.json").read_text(encoding="utf-8"))
FIELDS = [k for k in MAP if not k.startswith("_")]

def settings(**kw):
    d.execute_script("""return csrfFetch('/api/app/settings', {method:'PATCH',
      headers:{'Content-Type':'application/json'}, body: JSON.stringify(arguments[0])})""", kw)
    d.execute_script("OptionInfo._reset()")

def hover(field):
    """Close any window, then hover the ⓘ of `field`; the window's text."""
    d.execute_script("document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape'}));"
                     "document.body.dispatchEvent(new MouseEvent('click', {bubbles: true}))")
    d.execute_script("""const b = document.querySelector(`.info-tip[data-field='${arguments[0]}']`);
      b.dispatchEvent(new MouseEvent('mouseout', {bubbles: true, relatedTarget: document.body}));
      b.dispatchEvent(new MouseEvent('mouseover', {bubbles: true}));""", field)
    text = ""
    for _ in range(30):
        time.sleep(0.1)
        text = d.execute_script("const p = document.querySelector('.info-tip-popup'); return p ? p.innerText : ''")
        if text and "…" not in text.splitlines()[-1]:
            break
    return text

try:
    d.get(f"http://127.0.0.1:{PORT}/")
    uiwait.settle(d, 4)

    print("1. Ein ⓘ je Feld")
    present = d.execute_script("return arguments[0].filter(id => document.getElementById(id))", FIELDS)
    check("Felder der Zuordnung im Panel gefunden", len(present) > 70, len(present))
    counts = d.execute_script("""return Object.fromEntries(arguments[0].map(id =>
      [id, document.querySelectorAll(`.info-tip[data-field='${id}']`).length]))""", present)
    bad = {k: v for k, v in counts.items() if v != 1}
    check("jedes genau ein ⓘ", not bad, bad)
    loose = d.execute_script("""return [...document.querySelectorAll('label.toggle-row > .info-tip[data-field]')]
      .map(b => b.dataset.field)""")
    check("Schalterzeile: ⓘ direkt am Namen, nicht frei in der Zeile", not loose, loose)
    for fid in ("boot_kernel", "display_manager", "ssh_askpass"):
        n = d.execute_script("""const i = document.getElementById(arguments[0]);
          const l = document.querySelector(`label[for='${arguments[0]}']`) || i.closest('label');
          return l.querySelectorAll('.info-tip').length""", fid)
        check(f"{fid}: eigenes ⓘ zeigt beides, kein zweites", n == 1, n)

    print("\n2. Sprachwechsel")
    lbl = lambda: d.execute_script("""const l = document.querySelector("label[for='boot_efi_mount_point']");
      return [l.innerText.trim(), !!l.querySelector('.info-tip')]""")
    check("Deutsch mit ⓘ", lbl() == ["EFI-Mountpunkt", True], lbl())
    d.execute_async_script("const done = arguments[0]; loadLang('en').then(() => { applyTranslations(); done(); })"); time.sleep(1.5)
    en = lbl()
    check("Englisch übersetzt, ⓘ bleibt", en[1] and en[0] and en[0] != "EFI-Mountpunkt", en)
    d.execute_async_script("const done = arguments[0]; loadLang('de').then(() => { applyTranslations(); done(); })"); time.sleep(1.5)
    check("zurück auf Deutsch", lbl() == ["EFI-Mountpunkt", True], lbl())

    print("\n3. Ohne Freigabe")
    settings(options_asked=True, read_host_options=False)
    txt = hover("timezone")
    check("Optionsname", "time.timeZone" in txt, txt)
    check("Hinweis auf die Freigabe", "Vorschläge für Optionen" in txt, txt)
    check("keine Frage", not d.execute_script("return !!document.querySelector('.flow-dialog')"))

    print("\n4. Mit Freigabe")
    settings(read_host_options=True)
    txt = hover("timezone")
    # The list comes later: the open window fills itself in.
    for _ in range(40):
        if "null or string" in txt:
            break
        time.sleep(0.1)
        txt = d.execute_script("const p = document.querySelector('.info-tip-popup'); return p ? p.innerText : ''")
    check("Name, Typ, Beispiel, Beschreibung",
          all(s in txt for s in ("time.timeZone", "null or string without spaces",
                                 "America/New_York", "The time zone used")), txt)

    print("\n5. Kernel: eigene Erklärung und Option")
    txt = hover("boot_kernel")
    own = d.execute_script("return t('field.kernelInfo')")
    check("eigene Erklärung oben", txt.startswith(own.split("\n")[0][:30]), txt[:80])
    check("darunter boot.kernelPackages", "boot.kernelPackages" in txt and "override the Linux kernel" in txt, txt)

    print("\n6. Auswahl")
    d.execute_script("const s = document.getElementById('desktop_environment'); s.value = 'kde';")
    txt = hover("desktop_environment")
    check("KDE → plasma6", "services.desktopManager.plasma6.enable" in txt, txt)
    d.execute_script("const s = document.getElementById('desktop_environment'); s.value = 'none';")
    txt = hover("desktop_environment")
    check("keine Auswahl → Hinweis", "keine eigene NixOS-Option" in txt, txt)

    print("\n7. Unbekannt, Klick")
    txt = hover("hostname")
    check("unbekannte Option: Hinweis", "networking.hostName" in txt and "kennt das NixOS deiner Config nicht" in txt, txt)
    before = d.execute_script("return document.getElementById('ssh').checked")
    d.execute_script("document.querySelector(`.info-tip[data-field='ssh']`).click()"); time.sleep(0.6)
    check("Klick schaltet nicht", d.execute_script("return document.getElementById('ssh').checked") == before)
    txt = d.execute_script("const p = document.querySelector('.info-tip-popup'); return p ? p.innerText : ''")
    check("Klick zeigt das Fenster", "services.openssh.enable" in txt, txt)
finally:
    d.quit()

print()
if fails:
    print(f"{len(fails)} FEHLER: " + ", ".join(fails))
    sys.exit(1)
print("Alle Prüfungen bestanden.")
