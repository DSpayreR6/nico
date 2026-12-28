"""Browser-Test: "Weitere Optionen" im Rebuild-Dialog und einzelne Flake-Eingänge.

Entschieden (Martin, 2026-12-06): Der Dialog wurde zu voll. Oben steht, was
fast jeder braucht – Flake aktualisieren, abgesicherter Rebuild mit einer
Zeile, welche Grenzen gelten –, darunter der aufklappbare Bereich "Weitere
Optionen" im Stil der Admin-Rubriken (Modus, Grenzen, Nix-Meldungen,
Terminal, Befehlszeile, neu: einzelne Flake-Eingänge).

Regeln, die hier geprüft werden:
  1. Beim ersten Mal ist der Bereich zu.
  2. Öffnet der Dialog zu, gilt darin der Standard – gespeicherte Werte
     (Meldungen, Terminal) wirken nicht unsichtbar mit und werden auch
     nicht überschrieben.
  3. Was man aufgeklappt einstellt, bleibt nach dem Zuklappen stehen.
  4. Offen/zu wird sofort gemerkt (auch bei Abbrechen); öffnet der Dialog
     offen, gelten die gespeicherten Werte.
  5. Eingänge: nur bei "Flake aktualisieren", alle angehakt = alle, keiner
     angehakt sperrt "Starten", der Befehl nennt die Auswahl.
  6. Die Zeile unter dem abgesicherten Rebuild nennt die Grenzen.

Ruft nur die Dialogfunktion auf, startet keinen Rebuild.
"""
import json, os, pathlib, re, sys, threading, time

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
from nico.server import create_app
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.chrome.service import Service
import uiwait

PORT = int(os.environ.get("NICO_UI_PORT", 8849))  # run_all.py gives each test its own
settings = json.loads((pathlib.Path(os.environ["XDG_CONFIG_HOME"]) / "nico" / "settings.json")
                      .read_text(encoding="utf-8"))
cfg = pathlib.Path(settings["nixos_config_dir"])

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
def check(label, cond, got=None):
    print(("  OK   " if cond else "  FAIL ") + label + ("" if cond or got is None else f"  (war: {got})"))
    if not cond: fails.append(label)

def open_dialog(flake=True):
    d.execute_script("window._rboResult = undefined;"
                     "_showRebuildOptions({flake_mode: arguments[0]}, {mode: 'switch', hostname: 'vm'})"
                     "  .then(r => { window._rboResult = r; });", flake)
    time.sleep(1.2)

def result():
    for _ in range(20):
        r = d.execute_script("return window._rboResult;")
        if r is not None or d.execute_script("return window._rboResult === null;"):
            return r
        time.sleep(0.2)
    return "timeout"

def app_settings():
    return d.execute_async_script(
        "const done = arguments[0];"
        "fetch('/api/app/settings').then(r => r.json()).then(done).catch(() => done(null));")

def patch(obj):
    d.execute_async_script(
        "const done = arguments[1];"
        "csrfFetch('/api/app/settings', {method: 'PATCH', headers: {'Content-Type': 'application/json'},"
        "  body: JSON.stringify(arguments[0])}).then(() => done(true)).catch(() => done(false));", obj)

collapsed = lambda: d.execute_script(
    "return document.querySelector('.rbo-more')?.classList.contains('collapsed');")
shown = lambda el_id: d.find_element(By.ID, el_id).is_displayed()
checked = lambda el_id: d.find_element(By.ID, el_id).is_selected()
click = lambda el_id: d.execute_script("document.getElementById(arguments[0]).click();", el_id)
cmd = lambda: d.execute_script("return document.getElementById('_rbo-cmd')?.textContent || '';")

try:
    d.get(f"http://127.0.0.1:{PORT}/")
    uiwait.settle(d, 4)

    print("1. Erstes Öffnen: Bereich zu, oben nur das Wichtige")
    open_dialog()
    check("Bereich ist zu", collapsed() is True)
    check("Flake aktualisieren sichtbar", shown("_rbo-flake-update") or
          d.find_element(By.ID, "_rbo-flake-update").find_element(By.XPATH, "..").is_displayed())
    check("abgesicherter Rebuild sichtbar",
          d.find_element(By.ID, "_rbo-safe-row").is_displayed())
    for el_id, label in (("_rbo-mode", "Modus"), ("_rbo-cmd", "Befehlszeile"),
                         ("_rbo-safe-jobs", "Zahlenfelder")):
        check(f"{label} verborgen", not shown(el_id))
    title = d.execute_script("return document.getElementById('_rbo-more-toggle').textContent.trim();")
    check("Überschrift übersetzt", title and not title.startswith("rebuild.") and "__TODO__" not in title,
          title)
    click("_rbo-cancel"); result()

    print("\n2. Zu geöffnet: Standard gilt, Gespeichertes bleibt unangetastet")
    patch({"rebuild_verbose": True, "rebuild_terminal": True})
    open_dialog()
    check("Meldungen aus", not checked("_rbo-verbose"))
    check("Terminal aus", not checked("_rbo-terminal"))
    click("_rbo-ok")
    r = result()
    check("Ergebnis: switch, ohne Meldungen und Terminal",
          isinstance(r, dict) and r.get("mode") == "switch" and r.get("verbose") is False
          and r.get("useTerminal") is False, r)
    s = app_settings()
    check("gespeicherte Meldungen-Einstellung nicht überschrieben", s.get("rebuild_verbose") is True, s)

    print("\n3. Aufgeklappt eingestellt, wieder zugeklappt: Einstellung bleibt")
    open_dialog()
    click("_rbo-more-toggle"); time.sleep(0.3)
    check("Bereich offen", collapsed() is False)
    check("auch aufgeklappt Standard (Dialog öffnete zu)", not checked("_rbo-verbose"))
    click("_rbo-verbose")
    d.execute_script("const s=document.getElementById('_rbo-mode'); s.value='boot';"
                     "s.dispatchEvent(new Event('change'));")
    click("_rbo-more-toggle"); time.sleep(0.3)
    check("wieder zu", collapsed() is True)
    click("_rbo-ok")
    r = result()
    check("Ergebnis: boot mit Meldungen", isinstance(r, dict) and r.get("mode") == "boot"
          and r.get("verbose") is True, r)
    check("zu gemerkt", app_settings().get("rebuild_more_open") is False)

    print("\n4. Offen gemerkt (auch bei Abbrechen), dann gelten gespeicherte Werte")
    open_dialog()
    click("_rbo-more-toggle"); time.sleep(0.5)
    click("_rbo-cancel"); result()
    check("offen gemerkt trotz Abbrechen", app_settings().get("rebuild_more_open") is True)
    open_dialog()
    check("Dialog öffnet offen", collapsed() is False)
    check("Meldungen: gespeicherter Wert (an)", checked("_rbo-verbose"))
    check("Terminal: gespeicherter Wert (an)", checked("_rbo-terminal"))
    check("Modus trotzdem switch (nie gespeichert)",
          d.execute_script("return document.getElementById('_rbo-mode').value;") == "switch")
    click("_rbo-cancel"); result()

    print("\n5. Einzelne Flake-Eingänge")
    (cfg / "flake.nix").write_text("{ outputs = { ... }: { }; }\n", encoding="utf-8")
    (cfg / "flake.lock").write_text(json.dumps({
        "nodes": {"home-manager": {},
                  "nixpkgs": {"locked": {"lastModified": int(time.time()) - 5 * 86400 - 60}},
                  "solidcraft": {"locked": {"lastModified": int(time.time()) - 70 * 86400}},
                  "root": {"inputs": {"home-manager": "home-manager", "nixpkgs": "nixpkgs",
                                      "solidcraft": "solidcraft", "x": ["nixpkgs"]}}},
        "root": "root", "version": 7}), encoding="utf-8")
    patch({"rebuild_terminal": False})
    open_dialog()
    names = d.execute_script("return [...document.querySelectorAll('._rbo-input')].map(c => c.dataset.name);")
    check("drei Eingänge, follows weggelassen", names == ["home-manager", "nixpkgs", "solidcraft"], names)
    ages = d.execute_script(
        "return Object.fromEntries([...document.querySelectorAll('._rbo-input')].map(c => ["
        "  c.dataset.name, c.closest('label').querySelector('._rbo-input-age')?.textContent.trim() || '']));")
    check("Alter hinter dem Namen (5 Tage, 2 Monate)",
          "5" in ages.get("nixpkgs", "") and "2" in ages.get("solidcraft", "")
          and not any("{0}" in v or "rebuild." in v for v in ages.values()), ages)
    check("ohne Datum kein Alter", ages.get("home-manager") == "", ages)
    flake_on = checked("_rbo-flake-update")
    if flake_on:
        click("_rbo-flake-update")
    check("Flake-Update aus: Eingänge verborgen", not shown("_rbo-inputs"))
    click("_rbo-flake-update"); time.sleep(0.2)
    check("Flake-Update an: Eingänge sichtbar", shown("_rbo-inputs"))
    check("alle angehakt", all(d.execute_script(
        "return [...document.querySelectorAll('._rbo-input')].map(c => c.checked);")))
    c0 = cmd()
    check("Befehl: nix flake update ohne Namen",
          re.search(r"nix flake update --flake \S+ &&", c0) is not None, c0)
    hint_all = d.execute_script("return document.getElementById('_rbo-inputs-hint').textContent;")
    d.execute_script("document.querySelector('._rbo-input[data-name=\"nixpkgs\"]').click();")
    c1 = cmd()
    check("nixpkgs abgewählt: Befehl nennt die übrigen",
          re.search(r"nix flake update --flake \S+ home-manager solidcraft &&", c1) is not None, c1)
    hint_some = d.execute_script("return document.getElementById('_rbo-inputs-hint').textContent;")
    check("Hinweis wechselt", hint_some and hint_some != hint_all and "rebuild." not in hint_some,
          (hint_all, hint_some))
    for n in ("home-manager", "solidcraft"):
        d.execute_script(f"document.querySelector('._rbo-input[data-name=\"{n}\"]').click();")
    check("keiner angehakt: Starten gesperrt", not d.find_element(By.ID, "_rbo-ok").is_enabled())
    click("_rbo-flake-update")
    check("Flake-Update aus: Starten wieder frei", d.find_element(By.ID, "_rbo-ok").is_enabled())
    click("_rbo-flake-update")
    d.execute_script("document.querySelector('._rbo-input[data-name=\"solidcraft\"]').click();")
    click("_rbo-ok")
    r = result()
    check("Ergebnis: nur solidcraft", isinstance(r, dict) and r.get("updateFlake") is True
          and r.get("updateInputs") == ["solidcraft"], r)

    print("\n6. Zeile mit den Grenzen des abgesicherten Rebuilds")
    patch({"rebuild_more_open": False})
    open_dialog()
    if checked("_rbo-safe-mode"):
        click("_rbo-safe-mode"); time.sleep(0.3)
    check("Schalter aus: keine Zeile", not shown("_rbo-safe-line"))
    click("_rbo-safe-mode"); time.sleep(0.8)
    line = d.execute_script("return document.getElementById('_rbo-safe-line').textContent;")
    check("Schalter an: Zeile mit Zahlen, ohne offene Platzhalter",
          shown("_rbo-safe-line") and re.search(r"\d", line) and not re.search(r"\{\d\}", line)
          and not line.startswith("rebuild."), line)
    click("_rbo-cancel"); result()

finally:
    d.quit()

print()
if fails:
    print("FEHLGESCHLAGEN:", fails)
    os._exit(1)
print("ALLE PRÜFUNGEN BESTANDEN")
os._exit(0)
