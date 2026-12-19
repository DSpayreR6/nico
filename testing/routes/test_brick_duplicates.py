#!/usr/bin/env python3
"""Zwei Nix-Brix mit demselben Namen (Revision 2026-12-19, Befund 03).

Bricks werden nach Namen geführt. Bei zwei gleichnamigen ersetzte der zweite
den ersten, das Zerlegen entfernte beide aus dem Text, das Zusammensetzen
setzte nur einen wieder ein: Eine gültige Option verschwand, selbst wenn die
Aktion gar nichts änderte. Jetzt (brix.duplicate_brick_names):
  1. Brick-Aktion wird abgelehnt (ERR_BRICK_DUPLICATE mit Namen), Datei bytegleich
  2. Formular-Schreiben wird abgelehnt (nicht abbildbar), Datei bytegleich
  3. Öffnen nennt den Grund (unmappable_reason kind "bricks" mit Namen)
  4. Im Textmodus lässt sich einer umbenennen, danach geht alles wieder
  5. Home Manager: Normalisieren lässt die Datei unberührt

Lauf: nix-shell shell.nix --run "python testing/routes/test_brick_duplicates.py"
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

from nico import brix, config_manager, core, generator, hm_generator, server  # noqa: E402

FAILS = []
def check(name, cond, detail=""):
    print(("  OK   " if cond else "  FAIL ") + name + ("" if cond else f"  [{detail}]"))
    if not cond:
        FAILS.append(name)

(cfg / "config.json").write_text(json.dumps({"hosts_dir": "hosts", "hm_dir": "home"}), encoding="utf-8")
data = {"hostname": "vm", "username": "nico", "brick_blocks": {
    "extra": {"section": "TAIL", "order": 1,
              "text": brix.format_brick("TAIL", 1, "extra", "programs.htop.enable = true;")},
    "other": {"section": "TAIL", "order": 2,
              "text": brix.format_brick("TAIL", 2, "other", "programs.git.enable = true;")},
}}
config_manager.save_config(str(cfg), data)
text = generator.generate_configuration_nix(data)
first = brix.format_brick("TAIL", 1, "extra", "programs.htop.enable = true;")
second = brix.format_brick("TAIL", 3, "extra", "programs.iftop.enable = true;")
check("Ausgangstext enthält den ersten Brick", first in text)
text = text.replace(first, first + "\n" + second, 1)
CO = cfg / "configuration.nix"
CO.write_text(core.set_type_in_content(text, "co"), encoding="utf-8")
before = CO.read_bytes()

check("duplicate_brick_names findet 'extra'", brix.duplicate_brick_names(before.decode()) == ["extra"],
      brix.duplicate_brick_names(before.decode()))
check("ohne Doppelte: leere Liste", brix.duplicate_brick_names(generator.generate_configuration_nix(data)) == [])

app = server.create_app()
client = app.test_client()
page = client.get("/").get_data(as_text=True)
m = re.search(r'<meta name="csrf-token" content="([^"]+)"', page)
hdr = {"X-CSRF-Token": m.group(1) if m else "", "Content-Type": "application/json"}

print("1. Brick-Aktion")
r = client.delete("/api/brick/other?file=configuration.nix", headers=hdr)
body = r.get_json()
check("abgelehnt", body.get("success") is not True, body)
check("Fehler ERR_BRICK_DUPLICATE mit Namen",
      str(body.get("error", "")).startswith("ERR_BRICK_DUPLICATE") and "extra" in body.get("error", ""), body)
check("Datei bytegleich", CO.read_bytes() == before)
r = client.patch("/api/brick/other", headers=hdr, data=json.dumps(
    {"file": "configuration.nix", "content": "programs.git.enable = true;"}))
check("auch unveränderte Rückgabe abgelehnt, Datei bytegleich",
      r.get_json().get("success") is not True and CO.read_bytes() == before, r.get_json())

print("\n2. Formular-Schreiben")
r = client.post("/api/write", headers=hdr, data=json.dumps({"commit": False}))
check("nicht geschrieben", "configuration.nix" not in (r.get_json() or {}).get("written", []), r.get_json())
check("Datei bytegleich", CO.read_bytes() == before)
check("beide Optionen noch da",
      b"programs.htop.enable" in CO.read_bytes() and b"programs.iftop.enable" in CO.read_bytes())

print("\n3. Öffnen nennt den Grund")
d = client.get("/api/file?path=configuration.nix", headers=hdr).get_json()
reason = d.get("unmappable_reason") or {}
check("unmappable_reason kind 'bricks'", reason.get("kind") == "bricks", reason)
check("… mit dem Namen", reason.get("names") == ["extra"], reason)

print("\n4. Umbenennen im Textmodus, danach geht die Aktion")
fixed = d["content"].replace("#3 extra>", "#3 extra-2>").replace("</brick: extra>\n\n# <brick: TAIL / #3", "</brick: extra>\n\n# <brick: TAIL / #3")
# the second brick's end marker: the last "</brick: extra>" in the file
i = fixed.rfind("# </brick: extra>")
fixed = fixed[:i] + "# </brick: extra-2>" + fixed[i + len("# </brick: extra>"):]
r = client.post("/api/file", headers=hdr, data=json.dumps(
    {"files": [{"path": "configuration.nix", "content": fixed, "base": d.get("_base")}]})).get_json()
check("Textmodus-Speichern erlaubt", r.get("success") is True, r)
check("keine Doppelten mehr", brix.duplicate_brick_names(CO.read_text()) == [], brix.duplicate_brick_names(CO.read_text()))
r = client.delete("/api/brick/other?file=configuration.nix", headers=hdr).get_json()
check("Brick-Aktion geht wieder", r.get("success") is True, r)
now = CO.read_text()
check("beide früheren Doppelten erhalten", "programs.htop.enable" in now and "programs.iftop.enable" in now)

print("\n5. Home Manager")
hm = hm_generator.generate_home_nix({"hm_username": "nico", "hm_homedir": "/home/nico"})
end = hm.rfind("}")
hm_dup = (hm[:end] + brix.format_brick("TAIL", 1, "x", "programs.htop.enable = true;") + "\n\n"
          + brix.format_brick("TAIL", 2, "x", "programs.iftop.enable = true;") + "\n" + hm[end:])
out, _ = core.normalize_hm_content(hm_dup)
check("Normalisieren lässt die Datei unberührt", out == hm_dup)

print()
if FAILS:
    print(f"{len(FAILS)} FEHLER")
    sys.exit(1)
print("Alle Prüfungen bestanden.")
