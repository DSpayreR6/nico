#!/usr/bin/env python3
"""Desktops, die NixOS nicht zusammen baut (Martin, VM 2026-12-22).

GNOME und Cinnamon setzen beide `NIX_GSETTINGS_OVERRIDES_DIR`, jeder auf
seinen Pfad – der Rebuild brach ab. Die Paar-Prüfung über alle acht Desktops
(gegen nixos-26.11 und unstable) fand dazu einen Fehler in NiCo: SDDM ohne
X11 (nur COSMIC, Sway, Hyprland) braucht `sddm.wayland.enable`, sonst lehnt
NixOS den Bau ab.

Geprüft wird:
  1. Generator: SDDM ohne X11 schreibt die Wayland-Zeile, mit X11 nicht,
     andere Anmeldebildschirme nicht.
  2. Einlesen: die Zeile wird als Teil der Auswahl erkannt (kein
     Nix-Brick), erneutes Schreiben ergibt dieselbe Datei.
  3. Validator desktop_conflict: GNOME + Cinnamon (beide Pfade) ist ein
     Fehler, andere Paare nicht; auch verteilt auf gemeinsame Datei und
     Host-Datei, nur für diesen Host.
  4. Panel und Validator kennen dieselben Paare; Texte in allen Sprachen.

Die Paare selbst gegen NixOS: test_option_paths.py --nixpkgs (vor jedem
Release).

Lauf: nix-shell shell.nix --run "python testing/routes/test_desktop_conflict.py"
"""
import json, os, re, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
os.environ["XDG_CONFIG_HOME"] = tempfile.mkdtemp(prefix="nico-xdg-")

from nico import config_manager, generator, importer, validator  # noqa: E402
from nico.brix import strip_brick_blocks  # noqa: E402

fails = []
def check(label, cond, got=None):
    print(("  OK   " if cond else "  FAIL ") + label + ("" if cond or got is None else f"  (war: {got})"))
    if not cond: fails.append(label)

WL = f"{generator.SDDM_WAYLAND} = true;"

def gen(des, dm):
    data = {**config_manager.get_defaults(), "desktop_environment": "multi",
            "desktop_environments": des, "display_manager": dm}
    return generator.generate_configuration_nix(data)

print("1. Generator")
for des in (["cosmic", "sway"], ["cosmic", "hyprland"], ["sway", "hyprland"]):
    check(f"{'+'.join(des)} mit SDDM: Wayland-Zeile", WL in gen(des, "sddm"))
check("KDE + Sway mit SDDM (X11 da): keine Wayland-Zeile", WL not in gen(["kde", "sway"], "sddm"))
check("COSMIC + Sway mit COSMIC Greeter: keine Wayland-Zeile",
      WL not in gen(["cosmic", "sway"], "cosmic"))
check("COSMIC + Sway ohne Anmeldebildschirm: keine Wayland-Zeile",
      WL not in gen(["cosmic", "sway"], ""))

print("\n2. Einlesen")
text = gen(["cosmic", "sway"], "sddm")
clean = strip_brick_blocks(text)
rec = importer.parse_config(clean)
check("Auswahl erkannt", rec.get("desktop_environment") == "multi"
      and rec.get("desktop_environments") == ["cosmic", "sway"]
      and rec.get("display_manager") == "sddm", rec.get("desktop_environments"))
rest = importer.build_rest_brix(clean, rec)
check("Wayland-Zeile wird kein Nix-Brick", "sddm.wayland" not in rest, rest)
again = generator.generate_configuration_nix({**config_manager.get_defaults(), **rec})
check("erneutes Schreiben: dieselben Desktop-Zeilen",
      [l for l in again.splitlines() if "displayManager" in l or "sway" in l or "cosmic" in l]
      == [l for l in text.splitlines() if "displayManager" in l or "sway" in l or "cosmic" in l])

print("\n3. Validator desktop_conflict")
G = "  services.desktopManager.gnome.enable = true;\n"
C_OLD = "  services.xserver.desktopManager.cinnamon.enable = true;\n"
C_NEW = "  services.desktopManager.cinnamon.enable = true;\n"
CASES = {
    "GNOME + Cinnamon": (G + C_OLD, True),
    "GNOME + Cinnamon (neuer Pfad)": (G + C_NEW, True),
    "GNOME (alter Pfad) + Cinnamon": ("  services.xserver.desktopManager.gnome.enable = true;\n" + C_OLD, True),
    "GNOME allein": (G, False),
    "Cinnamon allein": (C_OLD, False),
    "GNOME + KDE": (G + "  services.desktopManager.plasma6.enable = true;\n", False),
    "GNOME + Cinnamon aus": (G + "  services.xserver.desktopManager.cinnamon.enable = false;\n", False),
}
for label, (body, expect) in CASES.items():
    d = Path(tempfile.mkdtemp(prefix="nico-val-"))
    (d / "configuration.nix").write_text("{ pkgs, ... }:\n{\n" + body + "}\n", encoding="utf-8")
    found = validator._rule_desktop_conflict(str(d), {}, False)
    if expect:
        check(f"{label}: Fehler", len(found) == 1 and found[0].severity == "error"
              and found[0].params == ["GNOME", "Cinnamon"], found)
    else:
        check(f"{label}: nichts", not found, found)
# Split over two files (Martin, 2026-12-22): GNOME in the shared root
# file, Cinnamon in one host's own. One panel form sees only one of them;
# the rule sees both for that host and nothing for the other host.
d = Path(tempfile.mkdtemp(prefix="nico-val-"))
(d / "flake.nix").write_text("{ outputs = { ... }: { }; }\n", encoding="utf-8")
(d / "configuration.nix").write_text("{ pkgs, ... }:\n{\n" + G + "}\n", encoding="utf-8")
for h, body in (("pc", C_NEW), ("laptop", "")):
    (d / "hosts" / h).mkdir(parents=True)
    (d / "hosts" / h / "configuration.nix").write_text("{ ... }:\n{\n" + body + "}\n", encoding="utf-8")
found = validator._rule_desktop_conflict(str(d), {}, True, host="pc")
check("gemeinsam GNOME + Host pc Cinnamon: Fehler für pc",
      len(found) == 1 and found[0].severity == "error", found)
found = validator._rule_desktop_conflict(str(d), {}, True, host="laptop")
check("Host laptop ohne Cinnamon: nichts", not found, found)
check("Regel steht im Katalog und hat eine Funktion",
      "desktop_conflict" in validator.RULE_MAP and "desktop_conflict" in validator._RULE_FNS)

print("\n4. Panel und Texte")
js = (ROOT / "nico" / "static" / "js" / "form.js").read_text(encoding="utf-8")
m = re.search(r"const DE_CONFLICTS = (\[.*?\]);", js)
panel = json.loads(m.group(1).replace("'", '"')) if m else None
check("form.js DE_CONFLICTS = validator.DESKTOP_CONFLICTS",
      panel == [list(p) for p in validator.DESKTOP_CONFLICTS], panel)
html = (ROOT / "nico" / "templates" / "index.html").read_text(encoding="utf-8")
check("Hinweis im Panel vorhanden", 'id="desktop-conflict-hint"' in html)
for lang in ("de", "en", "es", "fr", "ja", "ru", "zh"):
    data = json.loads((ROOT / "nico" / "static" / "lang" / f"{lang}.json").read_text(encoding="utf-8"))
    keys = ["field.desktopConflict", "validator.f.desktop_conflict", "validator.d.desktop_conflict",
            "validator.rule.desktop_conflict.label", "validator.rule.desktop_conflict.desc"]
    missing = [k for k in keys if not data.get(k)]
    check(f"{lang}: alle Texte da", not missing, missing)
    check(f"{lang}: Meldung hat {{0}} und {{1}}",
          "{0}" in data.get("validator.f.desktop_conflict", "")
          and "{1}" in data.get("validator.f.desktop_conflict", ""))

print()
if fails:
    print(f"FEHLGESCHLAGEN: {len(fails)}")
    sys.exit(1)
print("Alle Prüfungen bestanden.")
