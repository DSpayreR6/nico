"""Test: die Beschreibung der Einstellungen (nico/settings_spec.py) ist
vollständig und passt zum Rest von NiCo.

Die Einstellungen stehen einmal als Daten; Weboberfläche und NiCo Terminal
bauen ihre Zeilen daraus (Stufe A, Entscheidung 2026-12-25). Damit das so
bleibt, prüft dieser Test:

  * jeder Eintrag hat alle Felder mit erlaubten Werten – auch „wo anzeigen“
  * der Standardwert gleicht dem in config_manager.py
  * das Backend nimmt den Schlüssel an (Freigabeliste in routes/config.py)
  * Name, ⓘ und Rubrik gibt es in allen Sprachen
  * genannte Verhalten (options, before_on, before, after, show_if) sind
    bekannte Namen; feste Auswahlwerte haben Texte in allen Sprachen

Läuft ohne Server und ohne Browser.
"""
import json, pathlib, re, sys

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

from nico import settings_spec as spec  # noqa: E402
from nico.config_manager import DEFAULT_APP_SETTINGS, DEFAULT_CONFIG_SETTINGS  # noqa: E402

fails = []
def check(label, cond, got=None):
    print(("  OK   " if cond else "  FAIL ") + label + ("" if cond or got is None else f"  ({got})"))
    if not cond:
        fails.append(label)

FIELDS = {"key", "kind", "store", "group", "rubric", "label", "info",
          "default", "ui", "options", "before_on", "before", "after", "show_if"}

print("1. Aufbau jedes Eintrags")
keys = [e.get("key") for e in spec.SETTINGS]
check("keine doppelten Schlüssel", len(keys) == len(set(keys)), keys)
for e in spec.SETTINGS:
    k = e.get("key")
    check(f"{k}: genau die bekannten Felder", set(e) == FIELDS, sorted(set(e) ^ FIELDS))
    check(f"{k}: kind erlaubt", e.get("kind") in spec.KINDS, e.get("kind"))
    check(f"{k}: store erlaubt", e.get("store") in spec.STORES, e.get("store"))
    check(f"{k}: ui (wo anzeigen) erlaubt", e.get("ui") in spec.UIS, e.get("ui"))
    check(f"{k}: group erlaubt", e.get("group") in ("nico", "config"), e.get("group"))
    if e.get("kind") == "select":
        opts = e.get("options")
        fixed = isinstance(opts, list) and opts and all(
            isinstance(o, list) and len(o) == 2 for o in opts)
        check(f"{k}: Auswahl nennt ihre Quelle oder feste Werte",
              opts in spec.OPTION_SOURCES or fixed, opts)
        if fixed:
            check(f"{k}: Standardwert ist eine der festen Werte",
                  e.get("default") in [o[0] for o in opts], e.get("default"))
    else:
        check(f"{k}: keine Quelle ohne Auswahl", e.get("options") is None)
    check(f"{k}: before_on bekannt", e.get("before_on") in (None, *spec.BEFORE_ON))
    check(f"{k}: before_on nur bei Schaltern",
          e.get("before_on") is None or e.get("kind") == "switch")
    check(f"{k}: before bekannt", e.get("before") in (None, *spec.BEFORE))
    check(f"{k}: after bekannt", e.get("after") in (None, *spec.AFTER))
    check(f"{k}: show_if bekannt", e.get("show_if") in (None, *spec.SHOW_IF))

print("\n2. Standardwert und Backend")
src = (ROOT / "nico" / "routes" / "config.py").read_text(encoding="utf-8")
def allowlist(name):
    m = re.search(name + r"\s*=\s*frozenset\(\{(.*?)\}\)", src, re.S)
    return set(re.findall(r'"([a-z_]+)"', m.group(1))) if m else set()
app_keys, cfg_keys = allowlist("_APP_KEYS"), allowlist("_CONFIG_KEYS")
check("Freigabelisten gefunden", bool(app_keys) and bool(cfg_keys))
for e in spec.SETTINGS:
    k = e["key"]
    defaults = DEFAULT_APP_SETTINGS if e["store"] == "machine" else DEFAULT_CONFIG_SETTINGS
    check(f"{k}: Standardwert wie in config_manager.py", defaults.get(k, object()) == e["default"],
          defaults.get(k, "fehlt"))
    allowed = app_keys if e["store"] == "machine" else cfg_keys
    check(f"{k}: Backend nimmt den Schlüssel an", k in allowed)
    if e["store"] == "machine":
        check(f"{k}: group passt zum Speicherort", e["group"] == "nico")
    else:
        check(f"{k}: group passt zum Speicherort", e["group"] == "config")

print("\n3. Texte in allen Sprachen")
langs = {p.stem: json.loads(p.read_text(encoding="utf-8"))
         for p in sorted((ROOT / "nico" / "static" / "lang").glob("*.json"))}
check("sieben Sprachen", len(langs) == 7, sorted(langs))
for e in spec.SETTINGS:
    for field in ("label", "info", "rubric"):
        tkey = e[field]
        if tkey is None:
            continue
        missing = [l for l, d in langs.items() if not d.get(tkey)]
        check(f"{e['key']}: {field} {tkey} in allen Sprachen", not missing, missing)

print("\n4. Auswahl je Oberfläche")
web, term = spec.shown_in("web"), spec.shown_in("terminal")
check("Weboberfläche zeigt nichts, was nur ins Terminal gehört",
      all(e["ui"] != "terminal" for e in web))
check("Terminal zeigt nichts, was nur ins Web gehört",
      all(e["ui"] != "web" for e in term))

print("\n" + ("ALLE PRÜFUNGEN BESTANDEN" if not fails else f"FEHLGESCHLAGEN: {len(fails)}"))
sys.exit(1 if fails else 0)
