#!/usr/bin/env python3
"""VM-Test 2026-12-16 (Martin): Import aus /etc/nixos als zweiter Benutzer.

/etc/nixos war ein Symlink in das Home des ersten Benutzers (angelegt von
NiCos eigener Funktion). Der zweite Benutzer darf dort nicht lesen;
/api/import/check verschluckte den Lesefehler als „nicht vorhanden“, und
die Oberfläche behauptete, im konfigurierten Verzeichnis sei nichts – ohne
Grund. Jetzt meldet die Route status "unreadable" mit dem Ziel des Links,
und "missing", wenn wirklich nichts da ist.

Lauf: nix-shell shell.nix --run "python testing/routes/test_etc_import_unreadable.py"
"""
import json, os, re, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

xdg = Path(tempfile.mkdtemp(prefix="nico-xdg-"))
os.environ["XDG_CONFIG_HOME"] = str(xdg)
cfg = Path(tempfile.mkdtemp(prefix="nico-cfg-"))
base = Path(tempfile.mkdtemp(prefix="nico-etc-"))
(xdg / "nico").mkdir(parents=True)
(xdg / "nico" / "settings.json").write_text(
    json.dumps({"nixos_config_dir": str(cfg), "language": "de", "git_sync": False}),
    encoding="utf-8")
(cfg / "config.json").write_text(json.dumps({"hosts_dir": "hosts"}), encoding="utf-8")

from nico import importer, server  # noqa: E402

fails = []
def check(label, cond, got=None):
    print(("  OK   " if cond else "  FAIL ") + label + ("" if cond or got is None else f"  (war: {got})"))
    if not cond: fails.append(label)

client = server.create_app().test_client()

def status():
    return client.get("/api/import/check").get_json()

print("1. /etc/nixos lesbar mit configuration.nix")
home = base / "home-erster"
home.mkdir()
(home / "configuration.nix").write_text("{ ... }: { }\n", encoding="utf-8")
link = base / "etc-nixos"
link.symlink_to(home)
importer.ETC_NIXOS = link
r = status()
check("available", r.get("available") is True, r)
check("status ok", r.get("status") == "ok", r)
check("kein Ziel genannt", r.get("target") is None, r)

print("\n2. Symlink in ein fremdes Home ohne Leserecht")
os.chmod(home, 0o000)
try:
    if os.access(home, os.R_OK | os.X_OK):
        print("  SKIP läuft als root – Leserechte greifen nicht")
    else:
        r = status()
        check("nicht available", r.get("available") is False, r)
        check("status unreadable", r.get("status") == "unreadable", r)
        check("Ziel des Links genannt", r.get("target") == os.path.realpath(home), r)
finally:
    os.chmod(home, 0o755)

print("\n3. nichts da")
(home / "configuration.nix").unlink()
r = status()
check("status missing", r.get("status") == "missing", r)
check("kein Ziel genannt", r.get("target") is None, r)
importer.ETC_NIXOS = base / "gibt-es-nicht"
r = status()
check("fehlendes /etc/nixos: missing", r.get("status") == "missing", r)

print("\n4. Oberfläche hat beide Texte")
for lang in ("de", "en", "es", "fr", "ja", "ru", "zh"):
    d = json.loads((ROOT / "nico/static/lang" / f"{lang}.json").read_text(encoding="utf-8"))
    check(f"{lang}: etcUnreadable mit Platzhalter", "{0}" in d.get("import.etcUnreadable", ""))
    check(f"{lang}: introNoSource nennt /etc/nixos", "/etc/nixos" in d.get("import.introNoSource", ""))
js = (ROOT / "nico/static/js/setup.js").read_text(encoding="utf-8")
check("setup.js zeigt etcUnreadable", "import.etcUnreadable" in js)

print()
print("ALLE PRÜFUNGEN BESTANDEN" if not fails else f"FEHLGESCHLAGEN: {len(fails)}")
sys.exit(0 if not fails else 1)
