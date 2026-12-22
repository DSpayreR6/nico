#!/usr/bin/env python3
"""Die eigene imports-Zeile wird beim Einlesen erkannt (manifest Offen #9).

Ohne Flake schreibt der Generator `imports = [ ./hardware-configuration.nix ];`
in die configuration.nix. Das Einlesen kannte die Zeile nicht als Feld und
packte sie in einen Nix-Brick „imports“; der Generator lässt seine eigene
Zeile dann weg. Folge: Text → Panel fragte jedes Mal „Datei für das Panel
umbauen?“, obwohl NiCo die Datei selbst geschrieben hatte (gefunden
2026-12-18).

Erkannt wird nur genau die Form, die der Generator schreibt. Weitere
Einträge oder ein Flake (dort schreibt der Generator die Zeile nicht)
lassen sie ein Nix-Brick bleiben, wie bisher.

Lauf: nix-shell shell.nix --run "python testing/routes/test_imports_line.py"
"""
import json, os, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

xdg = Path(tempfile.mkdtemp(prefix="nico-xdg-"))
os.environ["XDG_CONFIG_HOME"] = str(xdg)

from nico import config_manager, core, generator  # noqa: E402
from nico.brix import extract_brick_blocks  # noqa: E402

fails = []
def check(label, cond, got=None):
    print(("  OK   " if cond else "  FAIL ") + label + ("" if cond or got is None else f"  (war: {got})"))
    if not cond: fails.append(label)

CO = "configuration.nix"
HW = "{ ... }: { fileSystems.\"/\" = { device = \"/dev/sda1\"; fsType = \"ext4\"; }; }\n"

def new_cfg(flake=False):
    cfg = Path(tempfile.mkdtemp(prefix="nico-cfg-"))
    (cfg / "config.json").write_text(json.dumps({"hosts_dir": "hosts"}), encoding="utf-8")
    (cfg / "hardware-configuration.nix").write_text(HW, encoding="utf-8")
    if flake:
        (cfg / "flake.nix").write_text("{ outputs = { self }: { }; }\n", encoding="utf-8")
    return cfg

def import_bricks(text):
    return [b["text"] for b in extract_brick_blocks(text).values() if "imports" in b["text"]]

def own_file(cfg):
    """configuration.nix exactly as a panel save writes it."""
    data = dict(config_manager.load_config(str(cfg)), hostname="kiste")
    text = generator.generate_configuration_nix(data)
    (cfg / CO).write_text(text, encoding="utf-8")
    return text

print("1. Von NiCo geschrieben, ohne Flake")
cfg = new_cfg()
text = own_file(cfg)
check("Generator schreibt die imports-Zeile",
      "imports = [ ./hardware-configuration.nix ];" in text, text)
check("Text → Panel fragt nicht", core.panel_changes(str(cfg), CO, text) is False)
after = core.restructured_text(str(cfg), CO, text)
check("kein Nix-Brick „imports“", not import_bricks(after), import_bricks(after))
check("Zeile bleibt erhalten", "imports = [ ./hardware-configuration.nix ];" in after, after)

print("\n2. Andere Leerzeichen, gleiche Bedeutung")
cfg = new_cfg()
text = own_file(cfg).replace("imports = [ ./hardware-configuration.nix ];",
                             "imports = [./hardware-configuration.nix];")
(cfg / CO).write_text(text, encoding="utf-8")
after = core.restructured_text(str(cfg), CO, text)
check("kein Nix-Brick „imports“", not import_bricks(after), import_bricks(after))
check("Zeile in NiCos Form", "imports = [ ./hardware-configuration.nix ];" in after, after)

print("\n3. Weitere Einträge: bleibt ein Nix-Brick")
cfg = new_cfg()
(cfg / "extra.nix").write_text("{ ... }: { }\n", encoding="utf-8")
text = own_file(cfg).replace("imports = [ ./hardware-configuration.nix ];",
                             "imports = [ ./hardware-configuration.nix ./extra.nix ];")
(cfg / CO).write_text(text, encoding="utf-8")
after = core.restructured_text(str(cfg), CO, text)
bricks = import_bricks(after)
check("Nix-Brick „imports“ mit beiden Einträgen",
      len(bricks) == 1 and "./extra.nix" in bricks[0], bricks)
check("keine zweite imports-Zeile", after.count("imports =") == 1, after)

print("\n4. Mit Flake: Zeile bleibt als Nix-Brick")
cfg = new_cfg(flake=True)
text = own_file(cfg)
check("Generator schreibt im Flake-Modus keine Zeile", "imports =" not in text, text)
text = text.replace("{ config, pkgs, lib, ... }: {",
                    "{ config, pkgs, lib, ... }: {\n\n  imports = [ ./hardware-configuration.nix ];", 1)
(cfg / CO).write_text(text, encoding="utf-8")
after = core.restructured_text(str(cfg), CO, text)
check("Zeile bleibt erhalten", "./hardware-configuration.nix" in after, after)
check("als Nix-Brick", len(import_bricks(after)) == 1, import_bricks(after))

print()
if fails:
    print(f"FEHLGESCHLAGEN: {len(fails)}")
    sys.exit(1)
print("Alle Prüfungen bestanden.")
