"""Test: ein neuer Start öffnet die eigene Config (Martin, 2026-12-25).

Bisher öffnete NiCo die zuletzt benutzte Config. Stand beim Beenden eine
andere (z. B. die des Raspi), zeigte und prüfte der nächste Start diese –
gemeint ist beim Start aber fast immer die eigene. Geprüft:
  1. andere Config offen, eigene vorhanden → eigene wird geöffnet
  2. eigene schon offen → nichts geändert
  3. keine eigene Config (frische Einrichtung) → nichts geändert
  4. Verzeichnis der eigenen fehlt → die offene bleibt
  5. main.py ruft es nur beim neuen Start, nicht beim Neustart in der
     Sitzung und nicht, wenn schon ein NiCo läuft

Läuft ohne Server und ohne Browser.
"""
import json, os, pathlib, re, sys, tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

tmp = pathlib.Path(tempfile.mkdtemp())
os.environ["XDG_CONFIG_HOME"] = str(tmp / "xdg")
os.environ["XDG_CACHE_HOME"] = str(tmp / "cache")
(tmp / "xdg" / "nico").mkdir(parents=True)
SETTINGS = tmp / "xdg" / "nico" / "settings.json"

from nico import config_manager  # noqa: E402
config_manager.APP_SETTINGS_FILE = SETTINGS

fails = []
def check(label, cond, got=None):
    print(("  OK   " if cond else "  FAIL ") + label + ("" if cond or got is None else f"  (war: {got})"))
    if not cond: fails.append(label)

own, other = tmp / "eigene", tmp / "raspi"
own.mkdir(); other.mkdir()

def settings(**kw):
    SETTINGS.write_text(json.dumps(kw), encoding="utf-8")

def active():
    return json.loads(SETTINGS.read_text(encoding="utf-8")).get("nixos_config_dir")

print("1. Andere Config offen")
settings(nixos_config_dir=str(other), own_config=str(own), configs=[str(own), str(other)])
check("meldet Wechsel", config_manager.open_own_at_start() is True)
check("eigene ist offen", active() == str(own), active())
check("Liste unverändert",
      json.loads(SETTINGS.read_text())["configs"] == [str(own), str(other)])

print("\n2. Eigene schon offen")
check("kein Wechsel", config_manager.open_own_at_start() is False)
check("eigene bleibt offen", active() == str(own), active())

print("\n3. Keine eigene Config")
settings(nixos_config_dir="")
check("kein Wechsel", config_manager.open_own_at_start() is False)
check("nichts geöffnet", not active(), active())

print("\n4. Verzeichnis der eigenen fehlt")
settings(nixos_config_dir=str(other), own_config=str(tmp / "weg"),
         configs=[str(tmp / "weg"), str(other)])
check("kein Wechsel", config_manager.open_own_at_start() is False)
check("die offene bleibt", active() == str(other), active())

print("\n5. Aufruf in main.py")
src = (ROOT / "nico" / "main.py").read_text(encoding="utf-8")
main = src[src.index("def main():"):]
call = main.find("open_own_at_start()")
check("main() ruft open_own_at_start", call > 0)
restart_return = main.find("return", main.find("_restart_port()"))
check("erst nach dem Neustart-Zweig", call > restart_return)
running = main.find("_serve_already_running_page")
check("erst nach dem Fall „läuft schon“", call > running)
check("vor dem Start des Servers", call < main.find("create_app()", running))

print("\n" + ("ALLE PRÜFUNGEN BESTANDEN" if not fails else f"FEHLGESCHLAGEN: {len(fails)}"))
sys.exit(1 if fails else 0)
