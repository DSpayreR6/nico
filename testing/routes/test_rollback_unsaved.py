#!/usr/bin/env python3
"""Zeitmaschine: kein Überschreiben ungesicherter Dateien, kein Mischstand
(Revision 2026-12-19, Befund 05; Entscheidung Martin: abbrechen und nennen).

  1. Eine Datei war in einem alten Sicherungspunkt, ist heute nicht mehr
     versioniert und hat anderen Inhalt: Wiederherstellen bricht ab
     (ERR_ROLLBACK_UNSAVED mit Namen), keine Datei verändert.
  2. Gleicher Inhalt wie im alten Sicherungspunkt: nichts geht verloren,
     das Wiederherstellen läuft.
  3. Fehler mitten im Wiederherstellen: alles zurück auf den Stand vorher
     (ERR_ROLLBACK_UNDONE), auch die unversionierte gleiche Datei bleibt.

Lauf: nix-shell shell.nix --run "python testing/routes/test_rollback_unsaved.py"
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

xdg = Path(tempfile.mkdtemp(prefix="nico-xdg-"))
os.environ["XDG_CONFIG_HOME"] = str(xdg)

from nico import git_manager  # noqa: E402

FAILS = []
def check(name, cond, detail=""):
    print(("  OK   " if cond else "  FAIL ") + name + ("" if cond else f"  [{detail}]"))
    if not cond:
        FAILS.append(name)


def git(cfg, *args):
    return subprocess.run(["git", *args], cwd=cfg, capture_output=True, text=True)


def setup(notes_today: str):
    """Commit A holds notes.txt ("alt"); commit B stops tracking it and
    ignores it; on disk it then holds `notes_today`."""
    cfg = Path(tempfile.mkdtemp(prefix="nico-rb-"))
    (cfg / "configuration.nix").write_text("{ ... }:\n{\n  # A\n}\n", encoding="utf-8")
    (cfg / "notes.txt").write_text("alt\n", encoding="utf-8")
    for a in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", "A"]):
        git(cfg, *a)
    a = git(cfg, "rev-parse", "HEAD").stdout.strip()
    git(cfg, "rm", "-q", "--cached", "notes.txt")
    (cfg / ".gitignore").write_text("notes.txt\n", encoding="utf-8")
    (cfg / "configuration.nix").write_text("{ ... }:\n{\n  # B\n}\n", encoding="utf-8")
    for x in (["add", "-A"], ["commit", "-q", "-m", "B"]):
        git(cfg, *x)
    (cfg / "notes.txt").write_text(notes_today, encoding="utf-8")
    return cfg, a


print("1. Heute anderer Inhalt, in keinem Sicherungspunkt")
cfg, a = setup("neu, nirgends gesichert\n")
ok, msg = git_manager.rollback(str(cfg), a[:7])
check("abgebrochen", not ok, msg)
check("ERR_ROLLBACK_UNSAVED mit Namen",
      msg.startswith("ERR_ROLLBACK_UNSAVED") and "notes.txt" in msg, msg)
check("notes.txt unverändert", (cfg / "notes.txt").read_text() == "neu, nirgends gesichert\n")
check("configuration.nix unverändert", "# B" in (cfg / "configuration.nix").read_text())

print("\n2. Heute derselbe Inhalt wie im alten Sicherungspunkt")
cfg, a = setup("alt\n")
ok, msg = git_manager.rollback(str(cfg), a[:7])
check("wiederhergestellt", ok, msg)
check("configuration.nix auf Stand A", "# A" in (cfg / "configuration.nix").read_text())
check("notes.txt da und unverändert", (cfg / "notes.txt").read_text() == "alt\n")

print("\n3. Fehler mitten im Wiederherstellen")
cfg, a = setup("alt\n")
(cfg / "zweite.nix").write_text("{ }\n", encoding="utf-8")
git(cfg, "add", "-A"); git(cfg, "commit", "-q", "-m", "C")
real_run = git_manager._run
def failing_run(args, cwd, **kw):
    if args[:1] == ["checkout"] and args[-1] == "notes.txt":
        return 1, "simulated failure"
    return real_run(args, cwd, **kw)
git_manager._run = failing_run
try:
    ok, msg = git_manager.rollback(str(cfg), a[:7])
finally:
    git_manager._run = real_run
check("gescheitert", not ok, msg)
check("ERR_ROLLBACK_UNDONE (zurückgenommen)", msg.startswith("ERR_ROLLBACK_UNDONE"), msg)
check("configuration.nix wieder auf Stand B", "# B" in (cfg / "configuration.nix").read_text())
check("zweite.nix wieder da", (cfg / "zweite.nix").is_file())
check("notes.txt weiter da", (cfg / "notes.txt").read_text() == "alt\n")
check("Arbeitsbaum sauber", git(cfg, "status", "--porcelain").stdout.strip() == "",
      git(cfg, "status", "--porcelain").stdout)

print()
if FAILS:
    print(f"{len(FAILS)} FEHLER")
    sys.exit(1)
print("Alle Prüfungen bestanden.")
