#!/usr/bin/env python3
"""Validator flatpak_no_portal, 2026-12-12.

Gefunden von test_option_paths --nixpkgs: i3 (oder kein Desktop) plus Flatpak
lehnt NixOS ab („To use Flatpak you must enable XDG Desktop Portals with
xdg.portal.enable“). Martin: NiCo schreibt die Portale nicht selbst – der
Nutzer will vielleicht lieber Flatpak abschalten. Der Validator meldet es als
Fehler; der Rebuild hält an, „trotzdem bauen“ bleibt möglich.

Die Regel ist vorsichtig: jede Desktop-Umgebung und jeder Wayland-Compositor
aus der Liste zählt als „bringt Portale mit“.

Lauf: nix-shell shell.nix --run "python testing/routes/test_flatpak_portal.py"
"""
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from nico import config_manager, generator, validator

fails = []
def check(label, cond, got=None):
    print(("  OK   " if cond else "  FAIL ") + label + ("" if cond or got is None else f"  (war: {got})"))
    if not cond:
        fails.append(label)


def findings(body: str) -> list:
    d = Path(tempfile.mkdtemp(prefix="nico-fp-"))
    (d / "configuration.nix").write_text("{ pkgs, lib, ... }:\n{\n" + body + "}\n", encoding="utf-8")
    return validator._rule_flatpak_no_portal(str(d), {}, False)


F = "  services.flatpak.enable = true;\n"
X = "  services.xserver.enable = true;\n"
CASES = {
    # (body, error expected)
    "i3 + Flatpak": (X + "  services.xserver.windowManager.i3.enable = true;\n" + F, True),
    "kein Desktop + Flatpak": (F, True),
    "Flatpak mit mkDefault": ("  services.flatpak.enable = lib.mkDefault true;\n", True),
    "nur xterm + Flatpak": (X + "  services.xserver.desktopManager.xterm.enable = true;\n" + F, True),
    "Portale an, aber false": (F + "  xdg.portal.enable = false;\n", True),
    "GNOME + Flatpak": ("  services.desktopManager.gnome.enable = true;\n" + F, False),
    "KDE + Flatpak": ("  services.desktopManager.plasma6.enable = true;\n" + F, False),
    "XFCE + Flatpak": (X + "  services.xserver.desktopManager.xfce.enable = true;\n" + F, False),
    "Sway + Flatpak": ("  programs.sway.enable = true;\n" + F, False),
    "Hyprland + Flatpak": ("  programs.hyprland.enable = true;\n" + F, False),
    "Cinnamon im Brick + Flatpak": (
        "  # ── Nix-Brick: desktop [DESK] ──\n"
        "  services.xserver.desktopManager.cinnamon.enable = true;\n"
        "  # ── End Nix-Brick: desktop ──\n" + F, False),
    "i3 + Portal-Block im Brick": (
        X + "  services.xserver.windowManager.i3.enable = true;\n" + F +
        "  xdg.portal = {\n    enable = true;\n"
        "    extraPortals = [ pkgs.xdg-desktop-portal-gtk ];\n"
        '    config.common.default = "*";\n  };\n', False),
    "i3 + wlr-Portal": (F + "  xdg.portal.wlr.enable = true;\n", False),
    "Flatpak aus": ("  services.flatpak.enable = false;\n", False),
    "Flatpak auskommentiert": ("  # services.flatpak.enable = true;\n", False),
    "i3 ohne Flatpak": (X + "  services.xserver.windowManager.i3.enable = true;\n", False),
}

print("Regel auf einzelnen Configs")
for label, (body, expect) in CASES.items():
    found = findings(body)
    if expect:
        check(f"{label}: Fehler", len(found) == 1 and found[0].severity == "error"
              and found[0].message_key == "validator.f.flatpak_no_portal", found)
    else:
        check(f"{label}: nichts", not found, found)

print("Vom Generator geschrieben")
for de, expect in (("i3", True), ("none", True), ("gnome", False), ("kde", False),
                   ("xfce", False), ("sway", False), ("hyprland", False)):
    data = dict(config_manager.DEFAULT_NIXOS_CONFIG)
    data.update(desktop_environment=de, flatpak_enable=True)
    d = Path(tempfile.mkdtemp(prefix="nico-fp-gen-"))
    (d / "configuration.nix").write_text(generator.generate_configuration_nix(data), encoding="utf-8")
    found = validator._rule_flatpak_no_portal(str(d), {}, False)
    check(f"Panel {de} + Flatpak: {'Fehler' if expect else 'nichts'}", bool(found) == expect, found)

print("Katalog")
rule = validator.RULE_MAP.get("flatpak_no_portal")
check("Regel steht im Katalog und hat eine Funktion",
      rule is not None and "flatpak_no_portal" in validator._RULE_FNS)
check("Stufe Fehler, liest nichts außerhalb", rule is not None and rule.severity == "error"
      and not rule.reads)

print("\n" + ("ALLE PRÜFUNGEN BESTANDEN" if not fails else f"FEHLGESCHLAGEN: {fails}"))
sys.exit(1 if fails else 0)
