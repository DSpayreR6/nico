"""Browser-Test: Der Optionen-Dialog vor dem Rebuild erscheint auch ohne Flakes.

Gemeldet aus der VM (2026-10-24): Bei einer Nicht-Flake-Config sprang NiCo
direkt in den Rebuild. Damit fehlten auch "im Terminal starten", "Befehl
kopieren" und der Schonmodus – alles Dinge, die nichts mit Flakes zu tun haben.
Ursache war ein früher Rücksprung in `_showRebuildOptions`, sobald
`flake_mode` falsch war.

Entschieden (Martin): Dialog immer zeigen, nur das Flake-Update ausgrauen statt
verstecken – so sieht man die Möglichkeit, ohne davon gestört zu werden.

Erweitert am 2026-11-01 um den Moduswähler (switch/boot/test): Das Backend
kannte die drei Modi längst, die Oberfläche schickte aber immer `switch`.

Der Test klickt den Rebuild **nicht** an: er prüft den Dialog und bricht dann
ab. Ein scharfer Rebuild würde in das laufende System eingreifen
(hinweisliste.txt: "Nie eine Route scharf aufrufen, die ins System eingreift").
"""
import json, os, pathlib, sys, threading, time

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
from nico.server import create_app
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.chrome.service import Service
import uiwait

PORT = int(os.environ.get("NICO_UI_PORT", 8795))  # run_all.py gives each test its own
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

try:
    d.get(f"http://127.0.0.1:{PORT}/")
    uiwait.settle(d, 4)

    print("1. Dialog erscheint ohne Flakes")
    # Direkt die Dialogfunktion aufrufen: der Weg über das Menü würde den
    # Fremddatei-Guard und das Speichern mitnehmen, die hier nichts prüfen.
    d.execute_script("window._rboResult = null;"
                     "_showRebuildOptions({flake_mode: false}, {mode: 'switch'})"
                     "  .then(r => { window._rboResult = r; });")
    time.sleep(1)
    box = d.find_elements(By.CSS_SELECTOR, ".dialog-box")
    check("Dialog ist offen", len(box) > 0)

    print("\n2. Alles Flake-unabhängige ist bedienbar")
    for element_id, label in (("_rbo-safe-mode", "Schonmodus"),
                              ("_rbo-verbose", "alle Meldungen"),
                              ("_rbo-terminal", "im Terminal starten"),
                              ("_rbo-copy", "Befehl kopieren"),
                              ("_rbo-ok", "Starten"),
                              ("_rbo-cancel", "Abbrechen")):
        els = d.find_elements(By.ID, element_id)
        enabled = bool(els) and els[0].is_enabled()
        check(f"{label} vorhanden und aktiv", enabled, f"gefunden={bool(els)}")

    # Seit 2026-11-15: `-v` nur auf Wunsch, ohne gespeicherten Wert aus.
    verbose_saved = d.execute_script(
        "return fetch('/api/app/settings').then(r => r.json()).then(a => a.rebuild_verbose);")
    check("alle Meldungen: zeigt den gespeicherten Stand (ohne Wert: aus)",
          d.find_element(By.ID, "_rbo-verbose").is_selected() == (verbose_saved is True),
          verbose_saved)

    print("\n3. Flake-Update ist ausgegraut, nicht versteckt")
    flake = d.find_elements(By.ID, "_rbo-flake-update")
    check("Schalter ist da", len(flake) > 0)
    check("aber deaktiviert", bool(flake) and not flake[0].is_enabled())
    check("und nicht angehakt", bool(flake) and not flake[0].is_selected())
    row_classes = d.execute_script(
        "return document.getElementById('_rbo-flake-update')?.closest('label')?.className || '';")
    check("Zeile ist als inaktiv markiert", "row-inactive" in row_classes, row_classes)
    hint = d.execute_script(
        "const n = document.getElementById('_rbo-flake-update')?.closest('label')?.nextElementSibling;"
        "return n ? n.textContent.trim() : '';")
    check("Hinweis erklärt warum", bool(hint) and "__TODO__" not in hint, hint)

    print("\n4. Der angezeigte Befehl passt zum Nicht-Flake-Weg")
    cmd = d.execute_script("return document.getElementById('_rbo-cmd')?.textContent || '';")
    check("nennt nixos-rebuild switch", "nixos-rebuild switch" in cmd, cmd)
    check("kein --flake", "--flake" not in cmd, cmd)
    check("nennt -I nixos-config", "-I nixos-config=" in cmd, cmd)

    print("\n5. Schonmodus wirkt auf den Befehl")
    # Seit 2026-11-21 ist der Schalter ohne gespeicherten Wert aus (vorher an);
    # der Test klickt nicht blind, sondern stellt "an" her.
    gespeichert = d.execute_script(
        "return fetch('/api/app/settings').then(r => r.json()).then(a => a.rebuild_safe);")
    check("Schalter zeigt den gespeicherten Stand (ohne Wert: aus)",
          d.find_element(By.ID, "_rbo-safe-mode").is_selected() == (gespeichert is True),
          gespeichert)
    d.execute_script("const s=document.getElementById('_rbo-safe-mode'); if (!s.checked) s.click();")
    time.sleep(0.8)
    cmd2 = d.execute_script("return document.getElementById('_rbo-cmd')?.textContent || '';")
    check("--max-jobs 1 erscheint", "--max-jobs 1" in cmd2, cmd2)

    print("\n5b. Grenzen des Schonmodus: Vorschlag und eigene Werte")
    # Dazugekommen am 2026-11-13: statt fest `--max-jobs 1 --cores 4` schlägt
    # NiCo Werte aus dem freien Arbeitsspeicher vor (buildlimits.py), ein
    # leeres Feld heißt "automatisch". Abschnitt 6 bricht ab, gespeichert
    # wird hier also nichts.
    import re as _re
    # Der Vorschlag wird aus dem Dialog gelesen, nicht noch einmal vom Server
    # geholt: der freie Speicher schwankt, und ein zweiter Abruf kann an einer
    # 2-GiB-Grenze einen Kern mehr oder weniger ergeben.
    hint = d.execute_script(
        "return {jobs: Number(document.getElementById('_rbo-safe-jobs').placeholder),"
        "        cores: Number(document.getElementById('_rbo-safe-cores').placeholder),"
        "        cpus: Number(document.getElementById('_rbo-safe-cores').max)};")
    check("der Vorschlag steht als Platzhalter in den Feldern: 1 Job, 1..Kernzahl Kerne",
          hint["jobs"] == 1 and 1 <= hint["cores"] <= hint["cpus"], hint)
    # Seit 2026-12-06 liegen die Felder unter "Weitere Optionen", das beim
    # ersten Öffnen zu ist (test_rebuild_more_options.py prüft den Bereich).
    d.execute_script("const m=document.querySelector('.rbo-more');"
                     "if (m.classList.contains('collapsed')) document.getElementById('_rbo-more-toggle').click();")
    felder = d.find_elements(By.ID, "_rbo-safe-jobs") + d.find_elements(By.ID, "_rbo-safe-cores")
    check("beide Felder sind da und sichtbar",
          len(felder) == 2 and all(f.is_displayed() for f in felder))
    setze = ("const e=document.getElementById(arguments[0]); e.value=arguments[1];"
             "e.dispatchEvent(new Event('input')); e.dispatchEvent(new Event('change'));")
    lies_cmd = "return document.getElementById('_rbo-cmd')?.textContent || '';"
    d.execute_script(setze, "_rbo-safe-jobs", "")
    d.execute_script(setze, "_rbo-safe-cores", "")
    cmd_auto = d.execute_script(lies_cmd)
    check("leere Felder → der Vorschlag steht im Befehl",
          f"--max-jobs {hint['jobs']} --cores {hint['cores']}" in cmd_auto, cmd_auto)
    erkl = d.execute_script(
        "return document.querySelector('#_rbo-safe-opts .hint')?.textContent.trim() || '';")
    check("die Erklärung nennt den Vorschlag, ohne offene Platzhalter",
          f"{hint['jobs']} × {hint['cores']}" in erkl and not _re.search(r"\{\d\}", erkl)
          and not erkl.startswith("rebuild."), erkl)
    d.execute_script(setze, "_rbo-safe-cores", "1")
    check("eigener Wert kommt im Befehl an", "--cores 1" in d.execute_script(lies_cmd))
    d.execute_script(setze, "_rbo-safe-cores", "99999")
    check("zu großer Wert wird auf die Kernzahl gezogen",
          d.execute_script("return document.getElementById('_rbo-safe-cores').value;")
          == str(hint["cpus"]))
    d.execute_script(setze, "_rbo-safe-cores", "0")
    check("zu kleiner Wert wird 1",
          d.execute_script("return document.getElementById('_rbo-safe-cores').value;") == "1")
    d.execute_script("document.getElementById('_rbo-safe-mode').click();")
    time.sleep(0.3)
    check("Schalter aus → Felder verschwinden und der Befehl ist ohne Grenzen",
          not d.find_element(By.ID, "_rbo-safe-opts").is_displayed()
          and "--max-jobs" not in d.execute_script(lies_cmd))

    print("\n6. Abbrechen startet nichts")
    d.execute_script("document.getElementById('_rbo-cancel').click();")
    time.sleep(0.5)
    check("Dialog geschlossen", not d.find_elements(By.ID, "_rbo-ok"))
    check("Ergebnis ist null (abgebrochen)",
          d.execute_script("return window._rboResult;") is None)

    print("\n7. Mit Flakes ist der Schalter bedienbar")
    d.execute_script("window._rboResult = null;"
                     "_showRebuildOptions({flake_mode: true}, {mode: 'switch', hostname: 'vm'})"
                     "  .then(r => { window._rboResult = r; });")
    time.sleep(1)
    flake2 = d.find_elements(By.ID, "_rbo-flake-update")
    check("Schalter aktiv", bool(flake2) and flake2[0].is_enabled())
    cmd3 = d.execute_script("return document.getElementById('_rbo-cmd')?.textContent || '';")
    check("Befehl nennt --flake", "--flake" in cmd3, cmd3)
    d.execute_script("document.getElementById('_rbo-cancel').click();")

    print("\n7b. Moduswähler switch / boot / test")
    # Dazugekommen am 2026-11-01. Das Backend kannte die drei Modi laengst
    # (routes/rebuild.py), die Oberflaeche schickte aber immer `switch`. Fuer
    # jemanden, der NiCo auf seinem echten Rechner ausprobiert, ist `test` der
    # Unterschied zwischen "ich riskiere mein bootfaehiges System" und "ich
    # starte notfalls neu" - darauf verweist auch die README.
    #
    # Eigener Dialog: Abschnitt 7 schliesst seinen in der letzten Zeile.
    d.execute_script("window._rboResult = null;"
                     "_showRebuildOptions({flake_mode: false}, {mode: 'switch'})"
                     "  .then(r => { window._rboResult = r; });")
    time.sleep(1.2)
    sel = d.find_elements(By.ID, "_rbo-mode")
    check("das Auswahlfeld ist da", len(sel) > 0)
    werte = d.execute_script(
        "const s=document.getElementById('_rbo-mode');"
        "return s ? [...s.options].map(o=>o.value) : [];")
    check("drei Modi in dieser Reihenfolge",
          werte == ["switch", "boot", "test"], werte)
    check("Vorgabe ist switch",
          d.execute_script("return document.getElementById('_rbo-mode')?.value;") == "switch")

    beschriftungen = d.execute_script(
        "const s=document.getElementById('_rbo-mode');"
        "return s ? [...s.options].map(o=>o.textContent.trim()) : [];")
    check("keine rohen Schlüssel in den Einträgen",
          all(b and not b.startswith("rebuild.") for b in beschriftungen), beschriftungen)
    check("kein __TODO__ in den Einträgen",
          not any("__TODO__" in b for b in beschriftungen), beschriftungen)
    check("jeder Eintrag nennt den Fachbegriff in Klammern",
          all(f"({m})" in b for m, b in zip(werte, beschriftungen)), beschriftungen)

    hinweis = d.execute_script(
        "return document.getElementById('_rbo-mode-hint')?.textContent.trim() || '';")
    check("unter dem Feld steht eine Erklärung",
          bool(hinweis) and "__TODO__" not in hinweis, hinweis)

    # Der Modus muss im kopierbaren Befehl ankommen - sonst zeigt NiCo etwas
    # anderes, als es tut.
    for modus in ("test", "boot", "switch"):
        d.execute_script(
            "const s=document.getElementById('_rbo-mode');"
            "s.value=arguments[0]; s.dispatchEvent(new Event('change'));", modus)
        time.sleep(0.3)
        cmd_m = d.execute_script("return document.getElementById('_rbo-cmd')?.textContent || '';")
        check(f"der Befehl nennt 'nixos-rebuild {modus}'",
              f"nixos-rebuild {modus}" in cmd_m, cmd_m)
        h = d.execute_script("return document.getElementById('_rbo-mode-hint')?.textContent.trim() || '';")
        check(f"die Erklärung wechselt mit ({modus})", bool(h), h)

    # Und der gewählte Modus muss aus dem Dialog herauskommen.
    d.execute_script(
        "const s=document.getElementById('_rbo-mode');"
        "s.value='test'; s.dispatchEvent(new Event('change'));"
        "document.getElementById('_rbo-ok').click();")
    time.sleep(0.6)
    ergebnis = d.execute_script("return window._rboResult;")
    check("der Dialog gibt den gewählten Modus zurück",
          isinstance(ergebnis, dict) and ergebnis.get("mode") == "test", ergebnis)

    print("\n8. Hinweistexte in allen sieben Sprachen")
    for p in sorted((ROOT / "nico" / "static" / "lang").glob("*.json")):
        texte = json.loads(p.read_text(encoding="utf-8"))
        for key in ("rebuild.optFlakeUpdateNoFlake", "rebuild.safeJobs", "rebuild.safeCores",
                    "rebuild.safeHint", "rebuild.safeHintFallback", "rebuild.optVerbose"):
            val = texte.get(key)
            check(f"{p.stem}: {key}", bool(val) and val != "__TODO__", val)
finally:
    d.quit()

print("\n" + ("ALLE PRÜFUNGEN BESTANDEN" if not fails else f"FEHLGESCHLAGEN: {fails}"))
sys.exit(1 if fails else 0)
