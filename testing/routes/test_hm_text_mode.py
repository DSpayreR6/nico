#!/usr/bin/env python3
"""Home-Manager-Datei bleibt im Textmodus (VM-Test 2026-12-18, Martin:
„der Schalter geht gleich wieder zurück“).

Das Umschalten schrieb #r korrekt in die Datei, aber das Einlesen
(core.read_config_file) baute eine HM-Datei für das Panel neu auf
(normalize_hm_content) – mit frischem Kopf und #p. Die Oberfläche sah #p und
zeigte wieder das Panel. Geprüft:
  1. Panel → Text: Datei auf der Platte #r, /api/file liefert #r und
     panel_mode r, der Inhalt ist der Text der Platte.
  2. Text → Panel: wieder #p, Inhalt wie bisher normalisiert.

Lauf: nix-shell shell.nix --run "python testing/routes/test_hm_text_mode.py"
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

from nico import hm_generator, server  # noqa: E402

(cfg / "config.json").write_text(json.dumps({"hosts_dir": "hosts", "hm_dir": "home"}), encoding="utf-8")
(cfg / "configuration.nix").write_text("{ ... }:\n{\n}\n", encoding="utf-8")
(cfg / "home").mkdir()
hm = cfg / "home" / "martin.nix"
hm.write_text(hm_generator.generate_home_nix(
    {"hm_username": "martin", "hm_homedir": "/home/martin"}), encoding="utf-8")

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
flag = lambda text: (re.search(r"^# nico-version: (?:[a-z]+#)?[0-9a-f]{8}#([pr])", text, re.M) or [None, None])[1]

check("Ausgang: Panel (#p)", flag(hm.read_text()) == "p", hm.read_text()[:120])

print("1. Panel → Text")
r = client.post("/api/file/panel-mode", headers=hdr,
                data=json.dumps({"path": "home/martin.nix", "mode": "r"})).get_json()
check("Umschalten ok", r.get("ok") is True, r)
check("Platte: #r", flag(hm.read_text()) == "r", hm.read_text()[:120])
d = client.get("/api/file?path=home/martin.nix", headers=hdr).get_json()
check("Einlesen: #r im Inhalt", flag(d.get("content", "")) == "r", d.get("content", "")[:120])
check("Einlesen: panel_mode r", d.get("panel_mode") == "r", d.get("panel_mode"))
check("Einlesen: Text wie auf der Platte", d.get("content") == hm.read_text())
check("Platte nach dem Einlesen weiter #r", flag(hm.read_text()) == "r")

# Revision 2026-12-19, Befund 09: Speichern im Textmodus normalisierte die
# Datei (core.normalize_hm_content) – neuer Kopf mit #p, Kommentar in einen
# Notiz-Brick verschoben, Reihenfolge neu. Gespeichert wird jetzt wie getippt,
# nur die Prüfsumme im Kopf wird neu berechnet.
VERSION_LINE = re.compile(r"^# nico-version:.*\n", re.M)

def save_text(rel, text):
    d = client.get(f"/api/file?path={rel}", headers=hdr).get_json()
    return client.post("/api/file", headers=hdr, data=json.dumps(
        {"files": [{"path": rel, "content": text, "base": d.get("_base")}]})).get_json()

print("\n1b. Bearbeiten und Speichern im Textmodus")
before = hm.read_text()
typed = before[:before.rfind("}")] + "  programs.git.enable = true;   # mein Kommentar\n}\n"
r = save_text("home/martin.nix", typed)
check("Speichern ok", r.get("success") is True, r)
disk = hm.read_text()
check("Platte: weiter #r", flag(disk) == "r", disk[:120])
check("Platte: Text wie getippt (außer Kopfzeile)",
      VERSION_LINE.sub("", disk) == VERSION_LINE.sub("", typed))
check("Kommentar an seiner Stelle, kein Notiz-Brick",
      "programs.git.enable = true;   # mein Kommentar" in disk and "imported-notes" not in disk)
d = client.get("/api/file?path=home/martin.nix", headers=hdr).get_json()
check("Erneutes Öffnen: panel_mode r", d.get("panel_mode") == "r", d.get("panel_mode"))
check("Erneutes Öffnen: Text wie auf der Platte", d.get("content") == disk)

print("\n1c. Datei ohne NiCo-Kopf, Config-Standard Textmodus")
cfg_json = json.loads((cfg / "config.json").read_text())
(cfg / "config.json").write_text(json.dumps({**cfg_json, "panel_default": "r"}), encoding="utf-8")
gast = cfg / "home" / "gast.nix"
plain = "{ config, pkgs, ... }:\n{\n  home.username = \"gast\";\n  # Notiz\n  home.stateVersion = \"24.05\";\n}\n"
gast.write_text(plain, encoding="utf-8")
edited = plain.replace("# Notiz", "# Notiz, geändert")
r = save_text("home/gast.nix", edited)
check("Speichern ok", r.get("success") is True, r)
check("Platte bytegleich mit dem Getippten", gast.read_text() == edited, gast.read_text()[:200])

print("\n1d. „Textmodus / kein Panel“ (panel_default x)")
(cfg / "config.json").write_text(json.dumps({**cfg_json, "panel_default": "x"}), encoding="utf-8")
edited2 = edited.replace("geändert", "nochmal geändert")
r = save_text("home/gast.nix", edited2)
check("Speichern ok", r.get("success") is True, r)
check("Platte bytegleich mit dem Getippten", gast.read_text() == edited2, gast.read_text()[:200])
(cfg / "config.json").write_text(json.dumps(cfg_json), encoding="utf-8")

print("\n2. Text → Panel")
r = client.post("/api/file/panel-mode", headers=hdr,
                data=json.dumps({"path": "home/martin.nix", "mode": "p"})).get_json()
check("Umschalten ok", r.get("ok") is True, r)
d = client.get("/api/file?path=home/martin.nix", headers=hdr).get_json()
check("Einlesen: #p", flag(d.get("content", "")) == "p" and d.get("panel_mode") == "p", d.get("panel_mode"))

print()
if FAILS:
    print(f"{len(FAILS)} FEHLER")
    sys.exit(1)
print("Alle Prüfungen bestanden.")
