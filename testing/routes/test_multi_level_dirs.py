#!/usr/bin/env python3
"""Mehrstufige Verzeichnisse für Home Manager und Hosts (Revision 2026-12-19, Befund 14).

config.json erlaubt `hm_dir: "users/home"` und `hosts_dir: "machines/x86"`
(config_manager.valid_dir_name). Verglichen wurde aber überall nur der erste
Pfadteil mit der ganzen Einstellung – eine Datei unter `users/home` galt nie
als Home-Manager-Datei, ein Host unter `machines/x86` nie als Host. Jetzt
config_manager.below: alle Teile werden verglichen, ein Nachbar wie
`users/home-alt` gehört nicht dazu.

Lauf: nix-shell shell.nix --run "python testing/routes/test_multi_level_dirs.py"
"""
import json
import os
import re
import sys
import tempfile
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

from nico import config_manager, core, generator, hm_generator, server  # noqa: E402

FAILS = []
def check(name, cond, detail=""):
    print(("  OK   " if cond else "  FAIL ") + name + ("" if cond else f"  [{detail}]"))
    if not cond:
        FAILS.append(name)

print("1. config_manager.below")
b = config_manager.below
check("users/home/a.nix → ('a.nix',)", b("users/home/a.nix", "users/home") == ("a.nix",))
check("users/home-alt/a.nix → None", b("users/home-alt/a.nix", "users/home") is None)
check("users/a.nix → None", b("users/a.nix", "users/home") is None)
check("das Verzeichnis selbst → None", b("users/home", "users/home") is None)
check("einstufig wie bisher", b("home/a.nix", "home") == ("a.nix",))
check("Schrägstrich am Ende egal", b("users/home/a.nix", "users/home/") == ("a.nix",))
check("Path-Objekt", b(Path("machines/x86/vm/default.nix"), "machines/x86") == ("vm", "default.nix"))

(cfg / "config.json").write_text(json.dumps(
    {"hosts_dir": "machines/x86", "hm_dir": "users/home"}), encoding="utf-8")
(cfg / "configuration.nix").write_text(
    generator.generate_configuration_nix({"hostname": "vm", "username": "nico"}), encoding="utf-8")

print("\n2. Erkennen")
check("HM-Datei unter users/home", core._is_hm_file(str(cfg), "users/home/nico.nix", "{ }"))
check("Nachbar users/home-alt keine HM-Datei",
      not core._is_hm_file(str(cfg), "users/home-alt/nico.nix", "{ }"))
check("Host unter machines/x86", core._host_of(str(cfg), "machines/x86/vm/default.nix") == "vm")
check("kein Host unter machines/x86-alt",
      core._host_of(str(cfg), "machines/x86-alt/vm/default.nix") is None)
check("tiefer liegende Datei ist kein Host-Default",
      core._host_of(str(cfg), "machines/x86/vm/sub/default.nix") is None)
check("Formular hinter der HM-Datei",
      core._form_kind(str(cfg), "users/home/nico.nix", None) == "module")
check("kein Formular hinter dem Nachbarn",
      core._form_kind(str(cfg), "users/home-alt/nico.nix", None) is None)

app = server.create_app()
client = app.test_client()
page = client.get("/").get_data(as_text=True)
m = re.search(r'<meta name="csrf-token" content="([^"]+)"', page)
hdr = {"X-CSRF-Token": m.group(1) if m else "", "Content-Type": "application/json"}

print("\n3. Anlegen, Öffnen, Ändern unter users/home")
r = client.post("/api/hm/create", headers=hdr, data=json.dumps(
    {"username": "nico", "home_dir": "/home/nico", "state_version": "24.05"})).get_json()
check("angelegt", r.get("success") is True and r.get("path") == "users/home/nico.nix", r)
files = client.get("/api/hm/files", headers=hdr).get_json().get("files", [])
check("in der HM-Liste", [f["path"] for f in files] == ["users/home/nico.nix"], files)
d = client.get("/api/file?path=users/home/nico.nix", headers=hdr).get_json()
check("Öffnen: Typ hm", d.get("file_type") == "hm", d.get("file_type"))
r = client.post("/api/hm/patch", headers=hdr, data=json.dumps(
    {"path": "users/home/nico.nix", "state_version": "25.05"})).get_json()
check("Ändern erlaubt", r.get("success") is True, r)
check("Wert geschrieben", '"25.05"' in (cfg / "users/home/nico.nix").read_text())

alt = cfg / "users" / "home-alt"
alt.mkdir(parents=True)
(alt / "nico.nix").write_text(hm_generator.generate_home_nix(
    {"hm_username": "nico", "hm_homedir": "/home/nico"}), encoding="utf-8")
alt_before = (alt / "nico.nix").read_bytes()
r = client.post("/api/hm/patch", headers=hdr, data=json.dumps(
    {"path": "users/home-alt/nico.nix", "state_version": "25.05"}))
check("Nachbar: Ändern abgelehnt", (r.get_json() or {}).get("error") == "ERR_NOT_HM_FILE", r.get_json())
check("Nachbar unverändert", (alt / "nico.nix").read_bytes() == alt_before)

print()
if FAILS:
    print(f"{len(FAILS)} FEHLER")
    sys.exit(1)
print("Alle Prüfungen bestanden.")
