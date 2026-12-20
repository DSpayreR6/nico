"""Test: every third-party component is declared in both places.

Found 2026-12-20: Lucide had been vendored for a long time and stood in
THIRD_PARTY_LICENSES.md, but the About dialog named only Prism.js. Rule
(vorgaben.txt, "Prism / Drittkomponenten"): every component vendored in the
repo or taken over (a colour palette) appears in THIRD_PARTY_LICENSES.md and
in the folded third-party list of the About dialog, with its purpose
translated into all seven languages.

Checks:
  1. every directory in nico/static/vendor/ has a section in the licence
     file that names its path;
  2. every section of the licence file has a row in the About dialog
     (data-third-party="<name>") and a licence name;
  3. taken-over palettes without a vendor directory are listed too;
  4. the purpose keys used by those rows exist in every language file, and the
     old single-line key about.thirdPartyVal is gone.

Runs without server and browser.
"""
import json, pathlib, re, sys

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
VENDOR = ROOT / "nico" / "static" / "vendor"
LICENSES = ROOT / "THIRD_PARTY_LICENSES.md"
INDEX = ROOT / "nico" / "templates" / "index.html"
LANG = ROOT / "nico" / "static" / "lang"

# Components taken over without files in vendor/: theme directory -> section.
PALETTES = {"catppuccin-mocha": "Catppuccin"}

fails = []
def check(label, cond, got=None):
    print(("  OK   " if cond else "  FAIL ") + label + ("" if cond or got is None else f"  ({got})"))
    if not cond:
        fails.append(label)

lic = LICENSES.read_text(encoding="utf-8")
sections = {}
for m in re.finditer(r"^## (.+)$", lic, re.M):
    name = m.group(1).strip()
    end = lic.find("\n---", m.end())
    sections[name] = lic[m.end(): end if end != -1 else len(lic)]

html = INDEX.read_text(encoding="utf-8")
m = re.search(r'<div[^>]*id="about-third-party".*?</table>', html, re.S)
about = m.group(0) if m else ""

print("1. vendor/ -> THIRD_PARTY_LICENSES.md")
for d in sorted(p for p in VENDOR.iterdir() if p.is_dir()):
    rel = f"nico/static/vendor/{d.name}/"
    owner = [n for n, body in sections.items() if rel in body]
    check(f"{rel} steht in einem Abschnitt", bool(owner))

print("2. THIRD_PARTY_LICENSES.md -> Info-Dialog")
check("aufklappbare Liste im Info-Dialog vorhanden", bool(about))
for name, body in sections.items():
    check(f"{name}: Lizenz angegeben", bool(re.search(r"^- License: \S+", body, re.M)))
    row = re.search(r'<tr data-third-party="%s">(.*?)</tr>' % re.escape(name), about, re.S)
    check(f"{name}: Zeile im Info-Dialog", bool(row))
    if row:
        lic_name = re.search(r"^- License: (\S+)", body, re.M)
        check(f"{name}: gleiche Lizenz im Info-Dialog",
              bool(lic_name) and lic_name.group(1) in row.group(1),
              lic_name.group(1) if lic_name else None)

print("3. Übernommene Paletten")
for theme, name in PALETTES.items():
    check(f"Theme {theme} existiert", (ROOT / "nico/static/themes" / theme).is_dir())
    check(f"{name} in THIRD_PARTY_LICENSES.md", name in sections)

print("4. Übersetzungen")
keys = sorted(set(re.findall(r'data-i18n="(about\.[^"]+)"', about)))
check("Zweck-Schlüssel gefunden", len(keys) >= len(sections), keys)
for p in sorted(LANG.glob("*.json")):
    data = json.loads(p.read_text(encoding="utf-8"))
    missing = [k for k in keys if not str(data.get(k, "")).strip()]
    check(f"{p.stem}: alle Schlüssel vorhanden", not missing, missing)
    check(f"{p.stem}: about.thirdPartyVal entfernt", "about.thirdPartyVal" not in data)

print()
if fails:
    print(f"FEHLGESCHLAGEN: {len(fails)}")
    sys.exit(1)
print("Alle Prüfungen bestanden.")
