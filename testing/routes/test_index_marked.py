#!/usr/bin/env python3
"""Teilmarkierung von außen (git add -p) bleibt erhalten, bis der Nutzer
„Weitermachen“ sagt (Revision 2026-12-19, Befund 11; Entscheidung Martin).

  1. Ohne Fremdmarkierung: kein Alarm, Speichern + Sicherungspunkt normal,
     stage_all läuft.
  2. Teilmarkierung von außen: index-check meldet sie; stage_all verweigert
     (ERR_INDEX_MARKED), der Sicherungspunkt auch (Header für die Seite),
     die Auswahl im Index bleibt unverändert.
  3. Optionsliste (on_marked="skip"): lässt den Index in Ruhe, kein Fehler.
  4. „Weitermachen“ (index-accept mit checkpoint): Sicherungspunkt entsteht,
     danach kein Alarm mehr.
  5. Die Merkdatei liegt im Cache (~/.cache/nico), nicht in der Config.

Lauf: nix-shell shell.nix --run "python testing/routes/test_index_marked.py"
"""
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

xdg = Path(tempfile.mkdtemp(prefix="nico-xdg-"))
cache = Path(tempfile.mkdtemp(prefix="nico-cache-"))
os.environ["XDG_CONFIG_HOME"] = str(xdg)
os.environ["XDG_CACHE_HOME"] = str(cache)
cfg = Path(tempfile.mkdtemp(prefix="nico-cfg-"))
(xdg / "nico").mkdir(parents=True)
(xdg / "nico" / "settings.json").write_text(
    json.dumps({"nixos_config_dir": str(cfg), "language": "de", "git_sync": False}),
    encoding="utf-8")
(cfg / "config.json").write_text(json.dumps({"hosts_dir": "hosts"}), encoding="utf-8")

from nico import config_manager, git_manager, server  # noqa: E402

FAILS = []
def check(name, cond, detail=""):
    print(("  OK   " if cond else "  FAIL ") + name + ("" if cond else f"  [{detail}]"))
    if not cond:
        FAILS.append(name)

def git(*args):
    return subprocess.run(["git", *args], cwd=cfg, capture_output=True, text=True).stdout

D = str(cfg)
config_manager.save_config(D, {"hostname": "vm", "username": "nico"})
(cfg / "notes.nix").write_text("{ }\n# eins\n", encoding="utf-8")
ok, msg = git_manager.init_repo(D)
check("Repo angelegt", ok, msg)
for k, v in (("user.email", "t@example.invalid"), ("user.name", "t")):
    git("config", k, v)
if not git("rev-parse", "-q", "--verify", "HEAD").strip():
    git_manager.auto_commit(D, "start")

app = server.create_app()
client = app.test_client()
page = client.get("/").get_data(as_text=True)
m = re.search(r'<meta name="csrf-token" content="([^"]+)"', page)
H = {"X-CSRF-Token": m.group(1) if m else "", "Content-Type": "application/json"}

print("1. Normalfall")
check("kein Alarm", client.get("/api/git/index-check").get_json() == {"marked": False})
(cfg / "notes.nix").write_text("{ }\n# zwei\n", encoding="utf-8")
ok, msg = git_manager.stage_all(D)
check("stage_all läuft", ok, msg)
check("danach kein Alarm (eigene Aufnahme gemerkt)", not git_manager.index_marked_outside(D))
ok, msg, _ = git_manager.auto_commit(D, "zwei")
check("Sicherungspunkt normal", ok, msg)

print("\n2. Teilmarkierung von außen")
(cfg / "notes.nix").write_text("{ }\n# drei\n", encoding="utf-8")
(cfg / "other.nix").write_text("{ }\n", encoding="utf-8")
git("add", "--", "notes.nix")            # only one of two changes marked
staged_before = git("diff", "--cached", "--name-only")
check("index-check meldet sie", client.get("/api/git/index-check").get_json() == {"marked": True})
ok, msg = git_manager.stage_all(D)
check("stage_all verweigert", not ok and msg == "ERR_INDEX_MARKED", (ok, msg))
ok, msg, _ = git_manager.auto_commit(D, "drei")
check("Sicherungspunkt verweigert", not ok and msg == "ERR_INDEX_MARKED", (ok, msg))
check("Auswahl unverändert", git("diff", "--cached", "--name-only") == staged_before,
      git("diff", "--cached", "--name-only"))
r = client.post("/api/git/commit", headers=H, data=json.dumps({"label": "x"}))
check("Seite bekommt X-NiCo-Index-Marked", r.headers.get("X-NiCo-Index-Marked") == "1",
      dict(r.headers))

print("\n3. Optionsliste im Hintergrund")
ok, msg = git_manager.stage_all(D, on_marked="skip")
check("kein Fehler", ok, msg)
check("Auswahl weiter unverändert", git("diff", "--cached", "--name-only") == staged_before)

print("\n4. „Weitermachen“")
head_before = git("rev-parse", "HEAD").strip()
r = client.post("/api/git/index-accept", headers=H, data=json.dumps({"checkpoint": True}))
check("index-accept ok", (r.get_json() or {}).get("success") is True, r.get_json())
check("Sicherungspunkt entstanden", git("rev-parse", "HEAD").strip() != head_before)
check("other.nix mit drin", "other.nix" in git("ls-files"))
check("kein Alarm mehr", client.get("/api/git/index-check").get_json() == {"marked": False})

print("\n5. Merkdatei")
marks = list((cache / "nico").glob("index-*"))
check("liegt im Cache", len(marks) == 1, marks)
check("nichts in der Config", not list(cfg.glob("index-*")))

print("\n6. Keine Merkdatei (erster Start nach dem Update, VM-Test 2026-12-20)")
# An older NiCo staged before a dry run and kept no note: index differs from
# HEAD, the note is missing. That is no outside selection.
(cfg / "notes.nix").write_text("{ }\n# vier\n", encoding="utf-8")
git("add", "--", "notes.nix")
(cfg / "notes.nix").write_text("{ }\n# fuenf\n", encoding="utf-8")   # like "MM"
for f in marks:
    f.unlink()
check("kein Alarm ohne Merkdatei", client.get("/api/git/index-check").get_json() == {"marked": False})
check("Merkdatei danach angelegt", len(list((cache / "nico").glob("index-*"))) == 1)
ok, msg, _ = git_manager.auto_commit(D, "fuenf")
check("Sicherungspunkt geht durch", ok, msg)
check("neuester Stand im Sicherungspunkt", "# fuenf" in git("show", "HEAD:notes.nix"))

print("\n7. Echte Auswahl bei vorhandener Merkdatei wird weiter erkannt")
(cfg / "notes.nix").write_text("{ }\n# sechs\n", encoding="utf-8")
git("add", "--", "notes.nix")
check("Merkdatei vorhanden", len(list((cache / "nico").glob("index-*"))) == 1)
check("Alarm wie bisher", git_manager.index_marked_outside(D))
git("reset", "-q", "--", "notes.nix")
check("ohne Auswahl wieder still", not git_manager.index_marked_outside(D))

print("\n8. flake.lock aus dem letzten Sicherungspunkt zurückholen")
(cfg / "flake.lock").write_text('{ "version": 7 }\n', encoding="utf-8")
ok, msg, _ = git_manager.auto_commit(D, "lock")
check("flake.lock im Sicherungspunkt", ok and "flake.lock" in git("ls-files"), msg)
(cfg / "flake.lock").write_text('{ "version": 7, "neu": 1 }\n', encoding="utf-8")
(cfg / "notes.nix").write_text("{ }\n# sieben\n", encoding="utf-8")   # a second, unbuilt change
ok, msg = git_manager.stage_all(D)            # NiCo stages before the build
check("stage_all vor dem Bau", ok, msg)
ok, msg = git_manager.restore_from_head(D, "flake.lock")
check("flake.lock zurückgeholt", ok and '"neu"' not in (cfg / "flake.lock").read_text(), msg)
check("danach kein Alarm", not git_manager.index_marked_outside(D))
# Same with a real outside selection beside it: it must stay recognisable.
(cfg / "flake.lock").write_text('{ "version": 7, "neu": 2 }\n', encoding="utf-8")
ok, msg = git_manager.stage_all(D)
(cfg / "other.nix").write_text("{ }\n# fremd\n", encoding="utf-8")
git("add", "--", "other.nix")                # selection made in a terminal
ok, msg = git_manager.restore_from_head(D, "flake.lock")
check("fremde Auswahl bleibt erkennbar", ok and git_manager.index_marked_outside(D), msg)

print()
if FAILS:
    print(f"{len(FAILS)} FEHLER")
    sys.exit(1)
print("Alle Prüfungen bestanden.")
