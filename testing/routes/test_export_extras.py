#!/usr/bin/env python3
"""ZIP-Export: keine ZIP im ZIP, übrige Dateien nur angehakt
(Revision 2026-12-19, Befund 10; Entscheidung Martin).

  1. /api/export/extras nennt die Dateien neben der Config, ohne ZIP-Dateien
     und ohne Config-Dateien.
  2. Export ohne Auswahl: nur die Config-Dateien, keine alte Sicherung.
  3. Export mit Auswahl: genau die angehakten kommen dazu; ein Name, den die
     Liste nicht anbietet, wird ignoriert.
  4. Die automatische Sicherung (backup_to_zip) bleibt vollständig.

Lauf: nix-shell shell.nix --run "python testing/routes/test_export_extras.py"
"""
import io
import json
import os
import re
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

xdg = Path(tempfile.mkdtemp(prefix="nico-xdg-"))
os.environ["XDG_CONFIG_HOME"] = str(xdg)
cfg = Path(tempfile.mkdtemp(prefix="nico-cfg-"))
(xdg / "nico").mkdir(parents=True)
(xdg / "nico" / "settings.json").write_text(
    json.dumps({"nixos_config_dir": str(cfg), "language": "de", "git_sync": False}),
    encoding="utf-8")

from nico import importer, server  # noqa: E402

FAILS = []
def check(name, cond, detail=""):
    print(("  OK   " if cond else "  FAIL ") + name + ("" if cond else f"  [{detail}]"))
    if not cond:
        FAILS.append(name)

(cfg / "config.json").write_text(json.dumps({"hosts_dir": "hosts"}), encoding="utf-8")
(cfg / "configuration.nix").write_text("{ ... }:\n{\n}\n", encoding="utf-8")
(cfg / "hosts" / "vm").mkdir(parents=True)
(cfg / "hosts" / "vm" / "default.nix").write_text("{ }\n", encoding="utf-8")
(cfg / "flake.lock").write_text("{}\n", encoding="utf-8")
(cfg / "nixos-rebuild.log").write_text("log\n", encoding="utf-8")
(cfg / "notizen.txt").write_text("privat\n", encoding="utf-8")
with zipfile.ZipFile(cfg / "nixos-config-2026-12-01-120000.zip", "w") as z:
    z.writestr("configuration.nix", "{ alt }")

app = server.create_app()
client = app.test_client()
page = client.get("/").get_data(as_text=True)
m = re.search(r'<meta name="csrf-token" content="([^"]+)"', page)
H = {"X-CSRF-Token": m.group(1) if m else ""}

CONFIG = {"config.json", "configuration.nix", "hosts/vm/default.nix", "flake.lock"}

def names(resp):
    return set(zipfile.ZipFile(io.BytesIO(resp.data)).namelist())

print("1. Angebotene Dateien")
ex = client.get("/api/export/extras", headers=H).get_json().get("extras", [])
check("Protokoll und Notizen angeboten", set(ex) == {"nixos-rebuild.log", "notizen.txt"}, ex)

print("\n2. Export ohne Auswahl")
got = names(client.get("/api/export", headers=H))
check("genau die Config-Dateien", got == CONFIG, got)
check("keine ZIP im ZIP", not any(n.endswith(".zip") for n in got), got)

print("\n3. Export mit Auswahl")
got = names(client.get("/api/export?include=notizen.txt&include=../etc/passwd"
                       "&include=nixos-config-2026-12-01-120000.zip", headers=H))
check("Config + notizen.txt, sonst nichts", got == CONFIG | {"notizen.txt"}, got)
got = names(client.get("/api/export?include=notizen.txt&include=nixos-rebuild.log", headers=H))
check("„Alle“: beide dabei", got == CONFIG | {"notizen.txt", "nixos-rebuild.log"}, got)

print("\n4. Automatische Sicherung bleibt vollständig")
zname = importer.backup_to_zip(str(cfg))
with zipfile.ZipFile(cfg / zname) as z:
    auto = set(z.namelist())
check("Notizen und Protokoll in der Sicherung", {"notizen.txt", "nixos-rebuild.log"} <= auto, auto)
check("keine alte ZIP in der Sicherung", not any(n.endswith(".zip") for n in auto), auto)

print()
if FAILS:
    print(f"{len(FAILS)} FEHLER")
    sys.exit(1)
print("Alle Prüfungen bestanden.")
