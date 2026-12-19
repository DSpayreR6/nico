#!/usr/bin/env python3
"""Every link from the interface into the help points at a section that exists.

Found 2026-12-06: since the help rework of 2026-11-21 the chapters on
version control are 5.x, but the "? Help" link of the foreign-file dialog
still led to #k7-4 and the one in "set remote" to #k7-3 – both sections
were gone, the browser just opened the help at the top. Nobody noticed,
because nothing compared the two sides.

Collects every `/help#<anchor>` in nico/static/js/ and nico/templates/
(the help itself aside) and checks that every language file of the help
(nico/templates/help/<lang>.html, since 2026-12-19) has `id="<anchor>"`:
the route picks the file by language, so the anchor must exist in all seven.

Lauf: nix-shell shell.nix --run "python testing/routes/test_help_links.py"
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HELP = ROOT / "nico" / "templates" / "help.html"
LANGS = ("de", "en", "es", "fr", "ja", "ru", "zh")
HELP_FILES = {l: ROOT / "nico" / "templates" / "help" / f"{l}.html" for l in LANGS}

ids = {l: set(re.findall(r'\bid="([^"]+)"', p.read_text(encoding="utf-8")))
       for l, p in HELP_FILES.items() if p.is_file()}
links = []
for path in sorted((ROOT / "nico" / "static" / "js").glob("*.js")) + \
        sorted((ROOT / "nico" / "templates").glob("*.html")):
    if path == HELP:
        continue
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        for anchor in re.findall(r"/help#([A-Za-z0-9_-]+)", line):
            links.append((path.relative_to(ROOT), n, anchor))

fails = []
missing = [l for l in LANGS if l not in ids]
if missing:
    print("  FAIL Hilfedateien fehlen:", missing)
    fails.append(f"Hilfedateien fehlen: {missing}")
print(f"{len(links)} Hilfe-Links gefunden")
for rel, n, anchor in links:
    lacking = [l for l in ids if anchor not in ids[l]]
    ok = not lacking
    print(("  OK   " if ok else "  FAIL ") + f"{rel}:{n} → #{anchor}"
          + ("" if ok else f"  (fehlt in: {lacking})"))
    if not ok:
        fails.append(f"{rel}:{n} #{anchor}")
if not links:
    fails.append("keine Links gefunden – prüft der Test noch etwas?")

print()
if fails:
    print("FEHLGESCHLAGEN:", fails)
    sys.exit(1)
print("ALLE PRÜFUNGEN BESTANDEN")
