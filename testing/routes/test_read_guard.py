#!/usr/bin/env python3
"""Wächter: keine direkte Lesestelle ohne Link-Prüfung
(Codex-Nachprüfung 2026-12-19, Restbefund 06).

Jedes Lesen einer Datei, die in der Config liegen kann, geht über
configfiles.read_text / read_bytes – die verweigern Links nach außen. Lesen
von NiCo-eigenen oder System-Dateien (Einstellungen, Sprachdateien, Cache,
/proc, /etc, Nix-Store) trägt am Zeilenende `# outside-config`; eine Stelle,
die selbst prüft, `# link-checked`. Jede andere direkte Lesestelle in nico/
ist ein Fehler: so kommt der Befund nicht über eine neue Stelle zurück.

Lauf: nix-shell shell.nix --run "python testing/routes/test_read_guard.py"
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
READ = re.compile(r"(?<!configfiles)\.read_text\(|(?<!configfiles)\.read_bytes\(|(?<![\w.])open\(|\.open\(")
MARK = re.compile(r"#.*\b(outside-config|link-checked)\b")

hits = []
for f in sorted((ROOT / "nico").rglob("*.py")):
    for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
        code = line.split("#", 1)[0]
        if not READ.search(code) or MARK.search(line):
            continue
        if re.search(r"\bos\.open\(|webbrowser\.open\(|\.Popen\(", code):
            continue
        hits.append(f"{f.relative_to(ROOT)}:{n}: {line.strip()}")

print("Direkte Lesestellen ohne Prüfung oder Markierung:")
for h in hits:
    print("  FAIL", h)
if hits:
    print(f"\n{len(hits)} FEHLER – configfiles.read_text/read_bytes verwenden "
          "oder begründet markieren (# outside-config / # link-checked)")
    sys.exit(1)
print("  keine\n\nAlle Prüfungen bestanden.")
