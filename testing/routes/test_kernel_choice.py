#!/usr/bin/env python3
"""Kernel-Auswahl im Panel, 2026-12-12.

Martin aus dem VM-Test: Abschnitt Boot bekommt „LTS | Neuester | Manuell“.
LTS schreibt nichts, Neuester `pkgs.linuxPackages_latest`, Manuell einen von
Hand eingetragenen Namen. NiCo liest nicht, welche Kernel das nixpkgs der
Config anbietet (das wäre Lesen außerhalb); geprüft wird nur die
Schreibweise. Setzt ein Nix-Brick den Kernel, sperrt das Panel die Auswahl.

Geprüft wird:
  1. brix.kernel_attr: erlaubte und abgelehnte Schreibweisen; die Prüfung
     in form.js (KERNEL_MANUAL_RE) urteilt gleich.
  2. Generator: LTS ohne Zeile, Neuester, Manuell (6.12 → linuxPackages_6_12),
     falsche Schreibweise ohne Zeile, kein zweiter Eintrag neben einem Brick.
  3. Import: _latest und _6_12/_zen kommen ins Panel; mkForce, ausdrückliches
     pkgs.linuxPackages und linuxKernel.packages bleiben Brick, Auswahl
     gesperrt. Die kernelPackages-Zeile der Datei bleibt in jedem Fall gleich.
  4. Validator kernel_latest_modules: Neuester mit NVIDIA/VirtualBox/ZFS →
     Hinweis; ohne Treiber, LTS oder Manuell → keiner.

Lauf: nix-shell shell.nix --run "python testing/routes/test_kernel_choice.py"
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

from nico import brix, config_manager, generator, nix_parser, server, validator  # noqa: E402

fails = []


def check(label, cond, got=None):
    print(("  OK   " if cond else "  FAIL ") + label
          + ("" if cond or got is None else f"  (war: {got})"))
    if not cond:
        fails.append(label)


def kernel_values(text):
    return [a.value_text.strip() for a in nix_parser.assignments(text)
            if tuple(a.path) == ("boot", "kernelPackages")]


# ── 1. Schreibweise ──────────────────────────────────────────────────────────
print("1. Schreibweise")
GOOD = {"6.12": "linuxPackages_6_12", "linuxPackages_6_12": "linuxPackages_6_12",
        "pkgs.linuxPackages_6_6": "linuxPackages_6_6", "linuxPackages_zen": "linuxPackages_zen",
        "linuxPackages_xanmod_latest": "linuxPackages_xanmod_latest",
        " linuxPackages_hardened ": "linuxPackages_hardened",
        "linuxPackages_latest": "linuxPackages_latest"}
BAD = ["", "linuxPackages", "6", "6.12.3", "linuxPackages_6.12", "linuxPackages-6-12",
       "linux_6_12", "pkgs.linuxKernel.packages.linux_6_12", "linuxPackages_", "6.12; rm"]
for text, want in GOOD.items():
    check(f"'{text}' → {want}", brix.kernel_attr(text) == want, brix.kernel_attr(text))
for text in BAD:
    check(f"'{text}' abgelehnt", brix.kernel_attr(text) is None, brix.kernel_attr(text))

js = (ROOT / "nico" / "static" / "js" / "form.js").read_text(encoding="utf-8")
m = re.search(r"const KERNEL_MANUAL_RE = /(.+)/;", js)
check("form.js: KERNEL_MANUAL_RE vorhanden", bool(m))
if m:
    js_re = re.compile(m.group(1))
    for text in list(GOOD) + BAD:
        if not text.strip():
            continue        # empty field: no error shown, nothing written
        py_ok = brix.kernel_attr(text) is not None
        js_ok = bool(js_re.match(text.strip()))
        check(f"form.js urteilt gleich: '{text}'", py_ok == js_ok, (py_ok, js_ok))

# ── 2. Generator ─────────────────────────────────────────────────────────────
print("2. Generator")
base = config_manager.get_defaults()
gen = lambda **kw: generator.generate_configuration_nix({**base, **kw})
check("LTS: keine Zeile", not kernel_values(gen(boot_kernel="lts")))
check("ohne Feld (ältere Daten): keine Zeile", not kernel_values(gen()))
check("Neuester", kernel_values(gen(boot_kernel="latest")) == ["pkgs.linuxPackages_latest"],
      kernel_values(gen(boot_kernel="latest")))
check("Manuell 6.12", kernel_values(gen(boot_kernel="manual", boot_kernel_manual="6.12"))
      == ["pkgs.linuxPackages_6_12"])
check("Manuell zen", kernel_values(gen(boot_kernel="manual", boot_kernel_manual="linuxPackages_zen"))
      == ["pkgs.linuxPackages_zen"])
check("Manuell falsche Schreibweise: keine Zeile",
      not kernel_values(gen(boot_kernel="manual", boot_kernel_manual="linuxPackages_6.12")))
check("Manuell leer: keine Zeile", not kernel_values(gen(boot_kernel="manual", boot_kernel_manual="")))
brick = {"my-kernel": {"section": "BOOT", "order": 1, "inactive": False,
                       "text": "  # <brick: BOOT / #1 my-kernel>\n"
                               "  boot.kernelPackages = lib.mkForce pkgs.linuxPackages_hardened;\n"
                               "  # </brick: my-kernel>\n"}}
t = gen(boot_kernel="latest", brick_blocks=brick)
check("Brick setzt Kernel: Panel schreibt keinen zweiten", kernel_values(t)
      == ["lib.mkForce pkgs.linuxPackages_hardened"], kernel_values(t))
check("… und Nix sieht kein doppeltes Attribut", not validator.duplicate_attrs_in(t))
inactive = {"my-kernel": {**brick["my-kernel"], "inactive": True,
                          "text": brick["my-kernel"]["text"].replace(
                              "  boot.kernelPackages", "  # boot.kernelPackages")}}
check("deaktivierter Brick sperrt nicht",
      brix.brix_set_option(inactive, ("boot", "kernelPackages")) is False)
nested = {"b": {"inactive": False, "text": "  # <brick: BOOT / #1 b>\n"
                "  boot = { kernelPackages = pkgs.linuxPackages_zen; };\n  # </brick: b>\n"}}
check("Brick in Blockform sperrt", brix.brix_set_option(nested, ("boot", "kernelPackages")))

# ── 3. Import ────────────────────────────────────────────────────────────────
print("3. Import")
app = server.create_app()
client = app.test_client()
page = client.get("/").get_data(as_text=True)
m = re.search(r'<meta name="csrf-token" content="([^"]+)"', page)
token = m.group(1) if m else ""
hdr = {"X-CSRF-Token": token, "Content-Type": "application/json"}

HEAD = ("{ config, lib, pkgs, ... }:\n\n{\n  imports = [ ./hardware-configuration.nix ];\n"
        "  boot.loader.systemd-boot.enable = true;\n")
TAIL = ("  networking.hostName = \"nixos\";\n"
        "  system.stateVersion = \"26.05\";\n}\n")
HW = "{ ... }:\n{\n  fileSystems.\"/\" = { device = \"/dev/sda1\"; fsType = \"ext4\"; };\n}\n"
# value in the file → (form value, manual name, locked)
IMPORTS = {
    "pkgs.linuxPackages_latest": ("latest", None, False),
    "pkgs.linuxPackages_6_12": ("manual", "linuxPackages_6_12", False),
    "pkgs.linuxPackages_zen": ("manual", "linuxPackages_zen", False),
    "lib.mkForce pkgs.linuxPackages_latest": (None, None, True),
    "pkgs.linuxPackages": (None, None, True),
    "pkgs.linuxKernel.packages.linux_6_12": (None, None, True),
}
for value, (want, manual, locked) in IMPORTS.items():
    for p in cfg.rglob("*"):
        if p.is_file() and p.suffix in (".nix", ".zip"):
            p.unlink()
    src = Path(tempfile.mkdtemp(prefix="nico-src-"))
    text = HEAD + f"  boot.kernelPackages = {value};\n" + TAIL
    (src / "configuration.nix").write_text(text, encoding="utf-8")
    (src / "hardware-configuration.nix").write_text(HW, encoding="utf-8")
    r = client.post("/api/import/run", headers=hdr, data=json.dumps(
        {"config_path": str(src / "configuration.nix"), "confirmed": True, "edit_mode": "p"}))
    check(f"{value}: Import erfolgreich", r.status_code == 200 and r.get_json().get("success"),
          r.get_json())
    written = (cfg / "configuration.nix").read_text(encoding="utf-8")
    check(f"{value}: Zeile in der Datei unverändert", kernel_values(written) == [value],
          kernel_values(written))
    d = client.get("/api/parse/co?path=configuration.nix").get_json()
    # Not a choice of the panel: the field holds what the cleared form
    # holds (parse/co is a complete form since 2026-12-26, EMPTY_FORM).
    from nico.config_manager import EMPTY_FORM
    shown = want or EMPTY_FORM["boot_kernel"]
    check(f"{value}: Feld = {want or '(nicht gesetzt, leeres Formular)'}",
          d.get("boot_kernel") == shown, d.get("boot_kernel"))
    if manual:
        check(f"{value}: Name = {manual}", d.get("boot_kernel_manual") == manual,
              d.get("boot_kernel_manual"))
    check(f"{value}: Auswahl {'gesperrt' if locked else 'frei'}",
          d.get("boot_kernel_in_brick") is locked, d.get("boot_kernel_in_brick"))
    if not locked:
        # Saving the form unchanged writes the same line back.
        form = {**config_manager.load_config(str(cfg)), **d}
        form.pop("_base", None)
        config_manager.save_config(str(cfg), form)
        again = (cfg / "configuration.nix").read_text(encoding="utf-8")
        check(f"{value}: erneutes Speichern unverändert", kernel_values(again) == [value],
              kernel_values(again))

# ── 4. Validator ─────────────────────────────────────────────────────────────
print("4. Validator kernel_latest_modules")
L = "  boot.kernelPackages = pkgs.linuxPackages_latest;\n"
CASES = {
    "Neuester + NVIDIA": (L + '  services.xserver.videoDrivers = [ "nvidia" ];\n', "NVIDIA"),
    "Neuester + VirtualBox": (L + "  virtualisation.virtualbox.host.enable = true;\n", "VirtualBox"),
    "Neuester + ZFS (Liste)": (L + '  boot.supportedFilesystems = [ "zfs" ];\n', "ZFS"),
    "Neuester + ZFS (Attrset)": (L + "  boot.supportedFilesystems.zfs = true;\n", "ZFS"),
    "Neuester + zwei": (L + '  services.xserver.videoDrivers = [ "nvidia" ];\n'
                        "  virtualisation.virtualbox.host.enable = true;\n", "NVIDIA, VirtualBox"),
    "Neuester ohne Treiber": (L + '  services.xserver.videoDrivers = [ "amdgpu" ];\n', None),
    "Neuester + VirtualBox aus": (L + "  virtualisation.virtualbox.host.enable = false;\n", None),
    "LTS + NVIDIA": ('  services.xserver.videoDrivers = [ "nvidia" ];\n', None),
    "Manuell + NVIDIA": ("  boot.kernelPackages = pkgs.linuxPackages_6_12;\n"
                         '  services.xserver.videoDrivers = [ "nvidia" ];\n', None),
    "Neuester auskommentiert + NVIDIA": ("  # " + L.strip() + "\n"
                                         '  services.xserver.videoDrivers = [ "nvidia" ];\n', None),
}
for label, (body, expect) in CASES.items():
    d = Path(tempfile.mkdtemp(prefix="nico-val-"))
    (d / "configuration.nix").write_text("{ pkgs, ... }:\n{\n" + body + "}\n", encoding="utf-8")
    found = validator._rule_kernel_latest_modules(str(d), {}, False)
    if expect:
        check(f"{label}: Hinweis mit {expect}",
              len(found) == 1 and found[0].params == [expect]
              and found[0].severity == "warning", found)
    else:
        check(f"{label}: kein Hinweis", not found, found)
check("Regel steht im Katalog und hat eine Funktion",
      "kernel_latest_modules" in validator.RULE_MAP
      and "kernel_latest_modules" in validator._RULE_FNS)

print("\n" + ("ALLE PRÜFUNGEN BESTANDEN" if not fails else f"FEHLGESCHLAGEN: {fails}"))
sys.exit(1 if fails else 0)
