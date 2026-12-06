#!/usr/bin/env python3
"""Revisionsbefund T19, Paket B (Entscheidung Martin 2026-12-06).

  1. „Lokale Änderungen verwerfen“ und „Remote-Stand übernehmen“ setzen nur
     noch versionierte Dateien zurück. `git clean -fd` löschte bis dahin jede
     unbekannte Datei endgültig – unentschiedene Fremddateien, eine geparkte
     config.json.kaputt-*, eine neue .nix aus einem Editor.
  2. Der Fremddatei-Dialog hat die Antwort „Löschen“: Die Routen löschen nur
     Dateien aus ihrer eigenen Liste, folgen keinem Link und lassen
     Config-Dateien in Ruhe.

Lauf: nix-shell shell.nix --run "python testing/routes/test_t19_paket_b.py"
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
os.environ["XDG_CONFIG_HOME"] = str(xdg)
base = Path(tempfile.mkdtemp(prefix="nico-t19b-"))
cfg = base / "cfg"
cfg.mkdir()
(xdg / "nico").mkdir(parents=True)
(xdg / "nico" / "settings.json").write_text(
    json.dumps({"nixos_config_dir": str(cfg), "language": "de", "git_sync": False}),
    encoding="utf-8")

from nico import git_manager as gm, server  # noqa: E402

fails = []


def check(label, cond, got=None):
    print(("  OK   " if cond else "  FAIL ") + label
          + ("" if cond or got is None else f"  (war: {got})"))
    if not cond:
        fails.append(label)


def git(*args, cwd=cfg):
    r = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
                       cwd=cwd, capture_output=True, text=True)
    return r.stdout.strip()


remote = base / "remote.git"
subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(remote)], check=True)
git("init", "-q", "-b", "main")
(cfg / "config.json").write_text(json.dumps({"hosts_dir": "hosts"}), encoding="utf-8")
(cfg / "configuration.nix").write_text("{ ... }: { }\n", encoding="utf-8")
(cfg / "notizen-alt.txt").write_text("versioniert, gehört nicht zur Config\n", encoding="utf-8")
git("add", "-A")
git("commit", "-qm", "start")
git("remote", "add", "origin", str(remote))
git("push", "-q", "-u", "origin", "main")


def make_leftovers():
    (cfg / "foto.jpg").write_text("x", encoding="utf-8")
    (cfg / "config.json.kaputt-2026-12-06").write_text("{kaputt", encoding="utf-8")
    (cfg / "neu.nix").write_text("{ ... }: { }\n", encoding="utf-8")
    (cfg / "configuration.nix").write_text("{ ... }: { geaendert = 1; }\n", encoding="utf-8")


LEFT = ("foto.jpg", "config.json.kaputt-2026-12-06", "neu.nix")

print("1a. Lokale Änderungen verwerfen")
make_leftovers()
ok, _ = gm.git_discard_changes(str(cfg))
check("erfolgreich", ok)
check("versionierte Änderung zurückgesetzt",
      (cfg / "configuration.nix").read_text(encoding="utf-8") == "{ ... }: { }\n")
for name in LEFT:
    check(f"unbekannte Datei bleibt: {name}", (cfg / name).exists())

print("1b. Remote-Stand übernehmen")
make_leftovers()
ok, _ = gm.git_reset_hard(str(cfg))
check("erfolgreich", ok)
check("versionierte Änderung zurückgesetzt",
      (cfg / "configuration.nix").read_text(encoding="utf-8") == "{ ... }: { }\n")
for name in LEFT:
    check(f"unbekannte Datei bleibt: {name}", (cfg / name).exists())

app = server.create_app()
c = app.test_client()
csrf = re.search(r'name="csrf-token" content="([^"]+)"', c.get("/").get_data(as_text=True)).group(1)
H = {"X-CSRF-Token": csrf}

print("2a. Fremddatei-Dialog: Löschen unversionierter Fremddateien")
outside = base / "draussen.txt"
outside.write_text("fremd", encoding="utf-8")
(cfg / "link.txt").symlink_to(outside)
(cfg / "behalten.log").write_text("x", encoding="utf-8")
pending = c.get("/api/git/foreign-files").get_json().get("pending", [])
check("Liste enthält die Kandidaten",
      {"foto.jpg", "link.txt", "behalten.log"} <= set(pending), pending)
r = c.post("/api/git/foreign-decide", headers=H, json={
    "include": [], "exclude": ["behalten.log"],
    "delete": ["foto.jpg", "link.txt", "neu.nix", "configuration.nix", "../draussen.txt"]})
d = r.get_json() or {}
check("200 und Liste der gelöschten", r.status_code == 200 and set(d.get("deleted", [])) == {"foto.jpg", "link.txt"}, d)
check("foto.jpg gelöscht", not (cfg / "foto.jpg").exists())
check("Link entfernt, sein Ziel nicht", not (cfg / "link.txt").is_symlink() and outside.exists())
check("Config-Dateien nie gelöscht (neu.nix, configuration.nix)",
      (cfg / "neu.nix").exists() and (cfg / "configuration.nix").exists())
check("Pfad nach außen ignoriert", outside.exists())
check("Ausnehmen wirkt weiter", "behalten.log" in (cfg / ".gitignore").read_text(encoding="utf-8"))

print("2b. Aufräumen: Löschen versionierter Fremddateien")
tracked = c.get("/api/git/foreign-files").get_json().get("tracked", [])
check("notizen-alt.txt ist versionierte Fremddatei", "notizen-alt.txt" in tracked, tracked)
head_before = git("rev-parse", "HEAD")
r = c.post("/api/git/foreign-cleanup", headers=H, json={"keep": [], "untrack": [],
                                                        "delete": ["notizen-alt.txt", "configuration.nix"]})
d = r.get_json() or {}
check("200 und gelöscht", r.status_code == 200 and d.get("deleted") == ["notizen-alt.txt"], d)
check("von der Platte weg", not (cfg / "notizen-alt.txt").exists())
check("nicht mehr versioniert", "notizen-alt.txt" not in git("ls-files"))
check("in der Historie noch da", git("show", f"{head_before}:notizen-alt.txt").startswith("versioniert"))
check("configuration.nix unberührt", (cfg / "configuration.nix").exists() and "configuration.nix" in git("ls-files"))

print()
if fails:
    print("FEHLGESCHLAGEN:", fails)
    sys.exit(1)
print("ALLE PRÜFUNGEN BESTANDEN")
