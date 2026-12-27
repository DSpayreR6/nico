"""Test: jedes Feld des Web-Panels gibt es auch in NiCo Terminal.

Die Felder stehen zweimal: im Web einzeln im HTML, gesammelt von
getFormData() (form.js), im Terminal in SECTIONS (nico/terminal/app.py).
Stufe A („Felder als Daten“, 2026-12-25) hätte eine gemeinsame Liste
gebracht; durch den Bau von NiCo Terminal deckt das Terminal alle Felder ab
(Abgleich 2026-12-27, Martin). Damit ein neues Feld nicht nur im Web
landet, vergleicht dieser Test die Schlüssel von getFormData() mit den
Feldern des Terminals.

Ausgenommen sind Merker ohne Eingabefeld (INTERNAL). Läuft ohne Server und
ohne Browser.
"""
import pathlib, re, sys

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

from nico.terminal import app  # noqa: E402

# Keys getFormData() sends that are no input field: page state and a value
# without its own field ('keyboard_variant': "no separate UI field yet").
INTERNAL = {"_host", "_co_path", "_co_ready", "_pkg_inactive_known", "keyboard_variant"}

fails = []
def check(label, cond, got=None):
    print(("  OK   " if cond else "  FAIL ") + label + ("" if cond or got is None else f"  ({got})"))
    if not cond:
        fails.append(label)

js = (ROOT / "nico" / "static" / "js" / "form.js").read_text(encoding="utf-8")
start = js.index("function getFormData()")
body = js[start:js.index("\n}\n", start)]
web = set(re.findall(r"^ {4}([a-z_][a-z_0-9]*):", body, re.M))
term = set(app.FIELDS)

check("getFormData() gefunden und gelesen", len(web) > 50, len(web))
check("Ausnahmen gibt es im Web noch (sonst Liste kürzen)", INTERNAL <= web, sorted(INTERNAL - web))
missing = sorted(web - INTERNAL - term)
check("jedes Feld des Web-Panels gibt es im Terminal", not missing, missing)

print("\n" + ("ALLE PRÜFUNGEN BESTANDEN" if not fails else f"FEHLGESCHLAGEN: {len(fails)}"))
sys.exit(1 if fails else 0)
