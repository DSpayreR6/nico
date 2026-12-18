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
