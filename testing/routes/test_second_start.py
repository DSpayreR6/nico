#!/usr/bin/env python3
"""Zweiter Start ohne Zwischenseite (Martin, 2026-12-25/27).

Läuft NiCo schon, öffnete der Tray es direkt, ein zweiter Start über `nico`
zeigte erst die Seite „NiCo läuft bereits“ mit *Neu starten* – „das will man
eigentlich nie“. Außerdem suchte `nico` nur auf 8421: lief NiCo auf 8422,
startete eine zweite. Jetzt ein Weg (instance.open_running) für beide:

  1. gleiche Version → laufende NiCo öffnen, keine Seite
  2. andere Version → Hinweisseite ohne Neustart-Knopf
  3. main() findet NiCo über instance.json auch auf einem anderen Port
  4. der Tray öffnet über denselben Weg

Lauf: nix-shell shell.nix --run "python testing/routes/test_second_start.py"
"""
import json, os, pathlib, sys, tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
xdg = pathlib.Path(tempfile.mkdtemp(prefix="nico-xdg-"))
os.environ["XDG_CONFIG_HOME"] = str(xdg)
os.environ["XDG_RUNTIME_DIR"] = str(xdg)
os.environ["BROWSER"] = "test"      # a browser exists, whatever machine this runs on
(xdg / "nico").mkdir(parents=True)
(xdg / "nico" / "settings.json").write_text(json.dumps({"language": "de"}), encoding="utf-8")

from nico import instance, main
from nico.tray import app as tray

fails = []
def check(label, cond, got=None):
    print(("  OK   " if cond else "  FAIL ") + label + ("" if cond or got is None else f"  (war: {got})"))
    if not cond: fails.append(label)

opened, served = [], []
import webbrowser
webbrowser.open = lambda url, *a, **k: opened.append(url) or True
main._serve_running_page = lambda port, page: served.append((port, page))
OWN = (main.get_version(), main.get_revision())

print("1. Gleiche Version")
main._running_identity = lambda port: OWN
main._second_start(8422)
check("laufende NiCo geöffnet", opened == ["http://127.0.0.1:8422/"], opened)
check("keine Seite", served == [], served)

print("\n2. Andere Version")
opened.clear()
main._running_identity = lambda port: ("0.1.0", "abc1234")
main._second_start(8422)
check("Seite statt direkt öffnen", len(served) == 1 and opened == [], (served, opened))
page = served[0][1] if served else ""
check("nennt beide Versionen", "0.1.0 (abc1234)" in page and OWN[0] in page)
check("kein Neustart-Knopf mehr", "btn-restart" not in page and "/restart" not in page)
check("Knopf zur laufenden NiCo", "btn-open" in page and "127.0.0.1:8422/" in page)

print("\n3. main() findet NiCo auf einem anderen Port")
calls = []
main._second_start = lambda port: calls.append(port)
main._nico_already_running = lambda port: port == 8423
instance.write(8423, "x")
main.create_app = lambda: (_ for _ in ()).throw(AssertionError("zweite NiCo gestartet"))
try:
    main.main()
    started = False
except AssertionError:
    started = True
check("über instance.json gefunden", calls == [8423], calls)
check("keine zweite NiCo", not started)
instance.remove()

print("\n4. Tray öffnet über denselben Weg")
opened.clear()
check("open_nico startet nichts", tray.open_nico({"port": 8424, "pid": 1, "version": ""}) is False)
check("… öffnet die laufende", opened == ["http://127.0.0.1:8424/"], opened)

print("\n" + ("ALLE PRÜFUNGEN BESTANDEN" if not fails else f"FEHLGESCHLAGEN: {len(fails)}"))
sys.exit(1 if fails else 0)
