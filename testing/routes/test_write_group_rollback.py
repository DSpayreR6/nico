#!/usr/bin/env python3
"""Dateigruppen: alle oder keine (Revision 2026-12-19, Befund 13).

  1. Textmodus, zwei Dateien, die zweite scheitert: die erste ist wieder wie
     vorher (Inhalt und Rechte), eine neu angelegte ist wieder weg;
     Antwort ERR_WRITE_RESTORED.
  2. Scheitert auch das Zurücknehmen: ERR_WRITE_PARTIAL, gesondert sichtbar.
  3. Sicherungspunkt *vor* einer Aktion (core.backup_checkpoint): scheitert
     flake.nix, ist configuration.nix wieder wie vorher.
  4. Sicherungspunkt *vor* einer Aktion (core.backup_checkpoint): scheitert
     er, bricht die Aktion ab, bevor sie etwas ändert (Flake anlegen).

Lauf: nix-shell shell.nix --run "python testing/routes/test_write_group_rollback.py"
"""
import json
import os
import re
import stat
import subprocess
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
(cfg / "config.json").write_text(json.dumps({"hosts_dir": "hosts", "hm_dir": "home"}), encoding="utf-8")

from nico import atomic, config_manager, core, generator, server  # noqa: E402

FAILS = []
def check(name, cond, detail=""):
    print(("  OK   " if cond else "  FAIL ") + name + ("" if cond else f"  [{detail}]"))
    if not cond:
        FAILS.append(name)

app = server.create_app()
client = app.test_client()
page = client.get("/").get_data(as_text=True)
m = re.search(r'<meta name="csrf-token" content="([^"]+)"', page)
hdr = {"X-CSRF-Token": m.group(1) if m else "", "Content-Type": "application/json"}

first = cfg / "eins.nix"
first.write_text("{ eins = 1; }\n", encoding="utf-8")
os.chmod(first, 0o640)
real_write = atomic.write_bytes

def fail_for(name):
    def w(path, data, mode=None):
        if Path(path).name == name:
            raise OSError("simulated: disk full")
        return real_write(path, data, mode)
    return w

def post_files(files):
    return client.post("/api/file", headers=hdr, data=json.dumps({"files": files}))

print("1. Textmodus: zweite Datei scheitert")
atomic.write_bytes = fail_for("zwei.nix")
try:
    r = post_files([{"path": "eins.nix", "content": "{ eins = 2; }\n"},
                    {"path": "neu.nix", "content": "{ neu = 1; }\n"},
                    {"path": "zwei.nix", "content": "{ zwei = 1; }\n"}])
finally:
    atomic.write_bytes = real_write
body = r.get_json() or {}
check("ERR_WRITE_RESTORED", body.get("error") == "ERR_WRITE_RESTORED", (r.status_code, body))
check("eins.nix wieder wie vorher", first.read_text() == "{ eins = 1; }\n", first.read_text())
check("Rechte erhalten (0640)", stat.S_IMODE(first.stat().st_mode) == 0o640,
      oct(stat.S_IMODE(first.stat().st_mode)))
check("neu angelegte Datei wieder weg", not (cfg / "neu.nix").exists())
check("zwei.nix nicht angelegt", not (cfg / "zwei.nix").exists())

print("\n2. Zurücknehmen scheitert auch")
atomic.write_bytes = fail_for("zwei.nix")
real_restore = atomic.Rollback.restore
atomic.Rollback.restore = lambda self: False
try:
    r = post_files([{"path": "eins.nix", "content": "{ eins = 3; }\n"},
                    {"path": "zwei.nix", "content": "{ zwei = 1; }\n"}])
finally:
    atomic.write_bytes = real_write
    atomic.Rollback.restore = real_restore
check("ERR_WRITE_PARTIAL", (r.get_json() or {}).get("error") == "ERR_WRITE_PARTIAL", r.get_json())
first.write_text("{ eins = 1; }\n", encoding="utf-8")

print("\n3. Sicherungspunkt vor einer Aktion scheitert")
data = {"hostname": "vm", "username": "nico"}
config_manager.save_config(str(cfg), data)
conf_before = generator.generate_configuration_nix(data)
(cfg / "configuration.nix").write_text(conf_before, encoding="utf-8")
for a in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", "start"]):
    subprocess.run(["git", *a], cwd=cfg, capture_output=True)
(cfg / "configuration.nix").write_text(conf_before + "\n", encoding="utf-8")   # uncommitted change
(cfg / ".git" / "index.lock").write_text("", encoding="utf-8")
err = core.backup_checkpoint(str(cfg), "test")
check("backup_checkpoint meldet den Fehler", (err or "").startswith("ERR_BACKUP_CHECKPOINT"), err)
r = client.post("/api/flake/create", headers=hdr, data=json.dumps({}))
body = r.get_json() or {}
check("Flake anlegen abgebrochen", str(body.get("error", "")).startswith("ERR_BACKUP_CHECKPOINT"),
      (r.status_code, body))
check("kein flake.nix angelegt", not (cfg / "flake.nix").exists())
check("configuration.nix unverändert", (cfg / "configuration.nix").read_text() == conf_before + "\n")
(cfg / ".git" / "index.lock").unlink()
check("ohne Fehler: None", core.backup_checkpoint(str(cfg), "test") is None)
nogit = Path(tempfile.mkdtemp(prefix="nico-nogit-"))
check("ohne Repository: None (nichts zu sichern)", core.backup_checkpoint(str(nogit), "test") is None)

print("\n4. Formular: configuration.nix und flake.nix gemeinsam")
r = client.post("/api/flake/create", headers=hdr, data=json.dumps({}))
check("Flake angelegt", (r.get_json() or {}).get("success") is True, r.get_json())
d = config_manager.load_config(str(cfg))
d["timezone"] = "Europe/Paris"
config_manager.save_config(str(cfg), d)      # writes configuration.nix itself
conf_now = (cfg / "configuration.nix").read_text()
flake_now = (cfg / "flake.nix").read_text()
atomic.write_bytes = fail_for("flake.nix")
try:
    r = client.post("/api/write", headers=hdr, data=json.dumps({"commit": False}))
finally:
    atomic.write_bytes = real_write
body = r.get_json() or {}
check("ERR_WRITE_RESTORED", body.get("error") == "ERR_WRITE_RESTORED", (r.status_code, body))
check("configuration.nix wieder wie vorher", (cfg / "configuration.nix").read_text() == conf_now)
check("flake.nix unverändert", (cfg / "flake.nix").read_text() == flake_now)

print()
if FAILS:
    print(f"{len(FAILS)} FEHLER")
    sys.exit(1)
print("Alle Prüfungen bestanden.")
