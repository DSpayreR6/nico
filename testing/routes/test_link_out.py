#!/usr/bin/env python3
"""Verknüpfungen nach außen: nie lesen, nie schreiben (Revision 2026-12-19, Befund 06).

Regel vom 2026-11-26 (vorgaben.txt): Eine Datei, die per Symlink von außerhalb
in die Config eingebunden ist, liest und schreibt NiCo nie. Der Durchlauf
(configfiles.scan) hielt sich daran, direkte Zugriffe auf feste Namen
(config.json, configuration.nix, Host-Dateien) und atomic.write_bytes, das
Links absichtlich folgt, nicht. Geprüft:
  1. config.json nach außen: nicht gelesen (Standardwerte), nicht geschrieben
  2. configuration.nix nach außen: Formular-Schreiben abgelehnt, Kopfzeile
     X-NiCo-Link-Out nennt die Datei, Ziel unverändert
  3. verknüpftes Elternverzeichnis (hosts → außen): Host-Datei nicht geschrieben
  4. Link innerhalb der Config: Schreiben geht hindurch, Link bleibt
  5. Link von außen in die Config (Fall /etc/nixos): Schreiben geht hindurch

Lauf: nix-shell shell.nix --run "python testing/routes/test_link_out.py"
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
out = Path(tempfile.mkdtemp(prefix="nico-outside-"))
(xdg / "nico").mkdir(parents=True)
(xdg / "nico" / "settings.json").write_text(
    json.dumps({"nixos_config_dir": str(cfg), "language": "de", "git_sync": False}),
    encoding="utf-8")

from nico import atomic, config_manager, configfiles, generator, server  # noqa: E402

FAILS = []
def check(name, cond, detail=""):
    print(("  OK   " if cond else "  FAIL ") + name + ("" if cond else f"  [{detail}]"))
    if not cond:
        FAILS.append(name)

print("1. config.json nach außen")
(out / "fremd.json").write_text(json.dumps({"hm_dir": "fremd"}), encoding="utf-8")
(cfg / "config.json").symlink_to(out / "fremd.json")
s = config_manager.load_config_settings(str(cfg))
check("nicht gelesen: Standardwert hm_dir", s.get("hm_dir") == "home", s.get("hm_dir"))
try:
    config_manager.save_config_settings(str(cfg), {"hosts_dir": "hosts"})
    check("Schreiben abgelehnt", False, "kein Fehler")
except configfiles.LinkOutError as exc:
    check("Schreiben abgelehnt (LinkOutError mit Name)", exc.rel == "config.json", exc.rel)
check("fremde Datei unverändert", json.loads((out / "fremd.json").read_text()) == {"hm_dir": "fremd"})
check("Link bleibt Link", (cfg / "config.json").is_symlink())
(cfg / "config.json").unlink()
(cfg / "config.json").write_text(json.dumps({"hosts_dir": "hosts", "hm_dir": "home"}), encoding="utf-8")

app = server.create_app()
client = app.test_client()
page = client.get("/").get_data(as_text=True)
m = re.search(r'<meta name="csrf-token" content="([^"]+)"', page)
hdr = {"X-CSRF-Token": m.group(1) if m else "", "Content-Type": "application/json"}

print("\n2. configuration.nix nach außen")
config_manager.save_config(str(cfg), {"hostname": "vm", "username": "nico"})
fremd = generator.generate_configuration_nix({"hostname": "fremd", "username": "x"})
(out / "conf.nix").write_text(fremd, encoding="utf-8")
(cfg / "configuration.nix").unlink(missing_ok=True)
(cfg / "configuration.nix").symlink_to(out / "conf.nix")
r = client.post("/api/write", headers=hdr, data=json.dumps({"commit": False}))
body = r.get_json(silent=True) or {}
check("nicht geschrieben", "configuration.nix" not in body.get("written", []), (r.status_code, body))
check("Kopfzeile nennt die Datei", r.headers.get("X-NiCo-Link-Out") == "configuration.nix",
      r.headers.get("X-NiCo-Link-Out"))
check("fremde Datei unverändert", (out / "conf.nix").read_text() == fremd)
check("Link bleibt Link", (cfg / "configuration.nix").is_symlink())
(cfg / "configuration.nix").unlink()

print("\n3. Elternverzeichnis nach außen verknüpft")
(out / "hosts" / "vm").mkdir(parents=True)
host_text = "{ ... }:\n{\n  networking.hostName = \"vm\";\n}\n"
(out / "hosts" / "vm" / "default.nix").write_text(host_text, encoding="utf-8")
(cfg / "hosts").symlink_to(out / "hosts", target_is_directory=True)
try:
    atomic.write_text(cfg / "hosts" / "vm" / "default.nix", "{ }\n")
    check("Host-Datei nicht geschrieben", False, "kein Fehler")
except configfiles.LinkOutError as exc:
    check("Host-Datei nicht geschrieben", exc.rel == "hosts/vm/default.nix", exc.rel)
try:
    config_manager.load_host_config(str(cfg), "vm")
except configfiles.LinkOutError:
    pass
check("fremde Host-Datei unverändert", (out / "hosts" / "vm" / "default.nix").read_text() == host_text)
(cfg / "hosts").unlink()

print("\n4. Link innerhalb der Config")
(cfg / "b.nix").write_text("{ }\n", encoding="utf-8")
(cfg / "a.nix").symlink_to(cfg / "b.nix")
atomic.write_text(cfg / "a.nix", "{ x = 1; }\n")
check("durchgeschrieben", (cfg / "b.nix").read_text() == "{ x = 1; }\n")
check("Link bleibt Link", (cfg / "a.nix").is_symlink())

print("\n5. Link von außen in die Config (Fall /etc/nixos)")
etc = Path(tempfile.mkdtemp(prefix="nico-etc-"))
(etc / "configuration.nix").symlink_to(cfg / "b.nix")
atomic.write_text(etc / "configuration.nix", "{ y = 2; }\n")
check("durchgeschrieben", (cfg / "b.nix").read_text() == "{ y = 2; }\n")
check("Link bleibt Link", (etc / "configuration.nix").is_symlink())

print("\n6. flake.nix nach außen: kein einziger Lesezugriff "
      "(Codex-Nachprüfung 2026-12-19, Restbefund 06)")
import io  # noqa: E402
config_manager.save_config(str(cfg), {"hostname": "vm", "username": "nico"})
flake_text = generator.generate_flake_nix(
    {"hostname": "vm", "username": "nico", "flake_hosts": []}, nixos_dir=str(cfg))
(out / "flake.nix").write_text(flake_text, encoding="utf-8")
(cfg / "flake.nix").symlink_to(out / "flake.nix")
target = (out / "flake.nix").resolve()
opened = []
real_open = io.open
def counting_open(file, *a, **kw):
    try:
        if Path(file).resolve() == target:
            opened.append(str(file))
    except (TypeError, OSError):
        pass
    return real_open(file, *a, **kw)
io.open = counting_open
import builtins  # noqa: E402
real_builtin_open = builtins.open
builtins.open = counting_open
try:
    for url in ("/api/flake/hosts", "/api/config"):
        opened.clear()
        r = client.get(url, headers=hdr)
        check(f"{url}: null Zugriffe auf das Ziel", not opened, opened)
        check(f"{url}: Hinweis nennt flake.nix", r.headers.get("X-NiCo-Link-Out") == "flake.nix",
              (r.status_code, r.headers.get("X-NiCo-Link-Out")))
finally:
    io.open = real_open
    builtins.open = real_builtin_open
check("fremde flake.nix unverändert", (out / "flake.nix").read_text() == flake_text)
(cfg / "flake.nix").unlink()

print("\n7. Gegenprobe: flake.nix als Link innerhalb der Config")
(cfg / "flake-echt.nix").write_text(flake_text, encoding="utf-8")
(cfg / "flake.nix").symlink_to(cfg / "flake-echt.nix")
r = client.get("/api/flake/hosts", headers=hdr)
body = r.get_json(silent=True) or {}
check("liest weiter", r.status_code == 200 and body.get("flake_mode") is True, (r.status_code, body))
check("kein Hinweis", r.headers.get("X-NiCo-Link-Out") is None, r.headers.get("X-NiCo-Link-Out"))

print()
if FAILS:
    print(f"{len(FAILS)} FEHLER")
    sys.exit(1)
print("Alle Prüfungen bestanden.")
