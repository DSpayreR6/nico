#!/usr/bin/env python3
"""Mehrere Desktop-Umgebungen, 2026-12-15 (manifest 0.28.0).

Martin: manche nutzen GNOME und KDE nebeneinander, bis 0.27 ging nur eine.
Auswahl „Mehrere …“ mit Häkchen-Liste, darunter der Anmeldebildschirm
(einer für alle, zwei lehnt NixOS ab), bei GNOME + KDE die
SSH-Passwortabfrage. Neu in der Liste: Cinnamon und COSMIC.

Geprüft wird:
  1. Generator: Einzelauswahl wie bisher; mehrere mit einem
     Anmeldebildschirm; „Keiner“ mit X11 schaltet LightDM ausdrücklich ab
     (NixOS schaltet ihn sonst selbst ein, geprüft 2026-12-15); askPassword
     nur bei GNOME + KDE.
  2. Formatnummer: #f4 nur bei mehreren Desktops; brix._DESKTOP_ON kennt
     genau die Optionen aus importer._DE_KEYS.
  3. Import über die Route: mehrere Desktops kommen ins Panel, erneutes
     Speichern ändert an der Datei nichts; was das Panel nicht abbilden
     kann (zwei Anmeldebildschirme, fremde askPassword-Zeile), bleibt
     Nix-Brick, die Datei bleibt gleich.
  4. Validator desktop_ssh_askpass.
  5. form.js/index.html stimmen mit dem Generator überein.

Lauf: nix-shell shell.nix --run "python testing/routes/test_multi_desktop.py"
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

from nico import brix, config_manager, core, fidelity, generator, importer, server, validator  # noqa: E402

fails = []


def check(label, cond, got=None):
    print(("  OK   " if cond else "  FAIL ") + label
          + ("" if cond or got is None else f"  (war: {got})"))
    if not cond:
        fails.append(label)


def desk(text):
    """The statements of the DESK section, without markers."""
    m = re.search(r"# ── DESK.*?\n(.*?)(?:\n\s*# ── |\Z)", text, re.S)
    return [l.strip() for l in (m.group(1) if m else "").splitlines() if l.strip() and l.strip() != "}"]


base = config_manager.get_defaults()
gen = lambda **kw: generator.generate_configuration_nix({**base, **kw})

# ── 1. Generator ─────────────────────────────────────────────────────────────
print("1. Generator")
SINGLE = {
    "gnome": ["services.xserver.enable = true;", "services.displayManager.gdm.enable = true;",
              "services.desktopManager.gnome.enable = true;"],
    "kde": ["services.xserver.enable = true;", "services.displayManager.sddm.enable = true;",
            "services.desktopManager.plasma6.enable = true;"],
    "xfce": ["services.xserver.enable = true;",
             "services.xserver.displayManager.lightdm.enable = true;",
             "services.xserver.desktopManager.xfce.enable = true;"],
    "cinnamon": ["services.xserver.enable = true;",
                 "services.xserver.displayManager.lightdm.enable = true;",
                 "services.xserver.desktopManager.cinnamon.enable = true;"],
    "cosmic": ["services.displayManager.cosmic-greeter.enable = true;",
               "services.desktopManager.cosmic.enable = true;"],
    "i3": ["services.xserver.enable = true;", "services.xserver.windowManager.i3.enable = true;"],
    "sway": ["programs.sway.enable = true;"],
    "hyprland": ["programs.hyprland.enable = true;"],
}
for de, want in SINGLE.items():
    got = desk(gen(desktop_environment=de))
    check(f"einzeln {de}", got == want, got)
    # Leftovers of a multi choice change nothing at a single desktop.
    got = desk(gen(desktop_environment=de, desktop_environments=["gnome", "kde"],
                   display_manager="lightdm", ssh_askpass="kde"))
    check(f"einzeln {de}: Reste der Mehrfachwahl ohne Wirkung", got == want, got)
check("Reihenfolge in DE_ORDER = Liste der Einzelauswahl",
      list(generator.DE_ORDER) == [d for d in SINGLE])

MULTI = {
    "GNOME + KDE, SDDM, Abfrage KDE": (
        dict(desktop_environments=["kde", "gnome"], display_manager="sddm", ssh_askpass="kde"),
        ["services.xserver.enable = true;", "services.displayManager.sddm.enable = true;",
         "services.desktopManager.gnome.enable = true;",
         "services.desktopManager.plasma6.enable = true;",
         'programs.ssh.askPassword = pkgs.lib.mkForce '
         '"${pkgs.kdePackages.ksshaskpass.out}/bin/ksshaskpass";']),
    "GNOME + KDE, GDM, Abfrage GNOME": (
        dict(desktop_environments=["gnome", "kde"], display_manager="gdm", ssh_askpass="gnome"),
        ["services.xserver.enable = true;", "services.displayManager.gdm.enable = true;",
         "services.desktopManager.gnome.enable = true;",
         "services.desktopManager.plasma6.enable = true;",
         'programs.ssh.askPassword = pkgs.lib.mkForce '
         '"${pkgs.seahorse}/libexec/seahorse/ssh-askpass";']),
    "GNOME + KDE ohne Abfrage": (
        dict(desktop_environments=["gnome", "kde"], display_manager="gdm", ssh_askpass=""),
        ["services.xserver.enable = true;", "services.displayManager.gdm.enable = true;",
         "services.desktopManager.gnome.enable = true;",
         "services.desktopManager.plasma6.enable = true;"]),
    "GNOME + Sway: Abfrage nur bei GNOME + KDE": (
        dict(desktop_environments=["sway", "gnome"], display_manager="gdm", ssh_askpass="gnome"),
        ["services.xserver.enable = true;", "services.displayManager.gdm.enable = true;",
         "services.desktopManager.gnome.enable = true;", "programs.sway.enable = true;"]),
    "i3 + Sway, Keiner: LightDM aus": (
        dict(desktop_environments=["i3", "sway"], display_manager=""),
        ["services.xserver.enable = true;",
         "services.xserver.displayManager.lightdm.enable = false;",
         "services.xserver.windowManager.i3.enable = true;", "programs.sway.enable = true;"]),
    "Sway + Hyprland, Keiner: kein X11": (
        dict(desktop_environments=["sway", "hyprland"], display_manager=""),
        ["programs.sway.enable = true;", "programs.hyprland.enable = true;"]),
    "Sway + Hyprland, LightDM: X11 an": (
        dict(desktop_environments=["sway", "hyprland"], display_manager="lightdm"),
        ["services.xserver.enable = true;",
         "services.xserver.displayManager.lightdm.enable = true;",
         "programs.sway.enable = true;", "programs.hyprland.enable = true;"]),
    "COSMIC + Hyprland, COSMIC Greeter": (
        dict(desktop_environments=["cosmic", "hyprland"], display_manager="cosmic"),
        ["services.displayManager.cosmic-greeter.enable = true;",
         "services.desktopManager.cosmic.enable = true;", "programs.hyprland.enable = true;"]),
    "Mehrere, aber leer": (dict(desktop_environments=[]), []),
    "unbekannter Anmeldebildschirm zählt als keiner": (
        dict(desktop_environments=["gnome", "xfce"], display_manager="greetd"),
        ["services.xserver.enable = true;",
         "services.xserver.displayManager.lightdm.enable = false;",
         "services.desktopManager.gnome.enable = true;",
         "services.xserver.desktopManager.xfce.enable = true;"]),
}
for label, (kw, want) in MULTI.items():
    got = desk(gen(desktop_environment="multi", **kw))
    check(f"mehrere: {label}", got == want, got)

# ── 2. Formatnummer ──────────────────────────────────────────────────────────
print("2. Formatnummer")
fmt = lambda text: core.get_file_format(text)
check("eine Umgebung: #f2", fmt(gen(desktop_environment="gnome")) == 2,
      fmt(gen(desktop_environment="gnome")))
check("mehrere, nur eine gewählt: #f2",
      fmt(gen(desktop_environment="multi", desktop_environments=["kde"],
              display_manager="sddm")) == 2)
two = gen(desktop_environment="multi", desktop_environments=["gnome", "kde"],
          display_manager="sddm", ssh_askpass="kde")
check("zwei Umgebungen: #f4", fmt(two) == 4, fmt(two))
check("Host-Datei mit zwei Umgebungen: #f4",
      fmt(generator.generate_host_nix({**base, "desktop_environment": "multi",
                                       "desktop_environments": ["sway", "hyprland"]},
                                      "laptop")) == 4)
# 2026-12-16 (VM test): one desktop with another login screen or none is
# "Several …" – a NiCo up to 0.27 would write the own one back.
for label, kw, want in [
    ("XFCE, Keiner", dict(desktop_environments=["xfce"], display_manager=""), 4),
    ("XFCE, SDDM", dict(desktop_environments=["xfce"], display_manager="sddm"), 4),
    ("XFCE, LightDM (sein eigener)", dict(desktop_environments=["xfce"], display_manager="lightdm"), 2),
    ("GNOME, Keiner", dict(desktop_environments=["gnome"], display_manager=""), 4),
    ("Sway, Keiner (ohne X11, nichts zu schreiben)", dict(desktop_environments=["sway"], display_manager=""), 2),
    ("i3, LightDM", dict(desktop_environments=["i3"], display_manager="lightdm"), 4),
]:
    text = gen(desktop_environment="multi", **kw)
    check(f"ein Desktop unter „Mehrere …“, {label}: #f{want}", fmt(text) == want, fmt(text))
check("GNOME mit altem GDM-Pfad ist sein eigener: kein #f4",
      not brix.desktop_own_login("  services.desktopManager.gnome.enable = true;\n"
                                 "  services.xserver.displayManager.gdm.enable = true;\n"))
check("Cinnamon unter altem Namen mit LightDM: kein #f4",
      not brix.desktop_own_login("  services.xserver.desktopManager.cinnamon.enable = true;\n"
                                 "  services.xserver.displayManager.lightdm.enable = true;\n"))
check("#f4 wird gelesen (SUPPORTED_FORMATS)", 4 in brix.SUPPORTED_FORMATS
      and brix.FILE_FORMAT == 4)
check("Datei ohne Marker bleibt #f3", brix.detect_content_format("{ ... }:\n{\n}\n") == 3)
check("zweiter Desktop im deaktivierten Brick zählt nicht",
      brix.desktop_count("  services.desktopManager.gnome.enable = true;\n"
                         "  # programs.sway.enable = true;\n") == 1)
check("GNOME alter und neuer Pfad sind ein Desktop",
      brix.desktop_count("  services.desktopManager.gnome.enable = true;\n"
                         "  services.xserver.desktopManager.gnome.enable = true;\n") == 1)
check("Desktop im Brick zählt mit",
      brix.desktop_count(gen(desktop_environment="gnome", brick_blocks={"cos": {
          "section": "DESK", "order": 1, "inactive": False,
          "text": "  # <brick: DESK / #1 cos>\n  services.desktopManager.cosmic.enable = true;\n"
                  "  # </brick: cos>\n"}})) == 2)
for name, key in importer._DE_KEYS:
    check(f"brix kennt {key}", brix.desktop_count(f"  {key} = true;\n") == 1)
check("brix kennt nichts darüber hinaus", brix.desktop_count(
    "  services.xserver.desktopManager.mate.enable = true;\n"
    "  services.desktopManager.plasma5.enable = true;\n") == 0)

# ── 2b. Hin und zurück: Generator → Importer → Generator ─────────────────────
# 2026-12-16 (VM test): "Several …" with XFCE alone and "None" came back as
# the single XFCE, and the next save wrote LightDM. Every desktop alone with
# every login screen, and every single choice, must survive the round trip.
print("2b. Hin und zurück, ein Desktop")
def roundtrip(**kw):
    text = gen(**kw)
    back = {k: v for k, v in importer.parse_config(text).items()
            if k in ("desktop_environment", "desktop_environments", "display_manager", "ssh_askpass")}
    return desk(text), desk(gen(**back))
for de in generator.DE_ORDER:
    a, b = roundtrip(desktop_environment=de)
    check(f"einzeln {de}", a == b, (a, b))
    for dm in ("", *generator.DM_LINE):
        a, b = roundtrip(desktop_environment="multi", desktop_environments=[de], display_manager=dm)
        check(f"„Mehrere …“ nur {de}, Anmeldung {dm or 'Keiner'}", a == b, (a, b))

# ── 3. Import ────────────────────────────────────────────────────────────────
print("3. Import")
app = server.create_app()
client = app.test_client()
page = client.get("/").get_data(as_text=True)
m = re.search(r'<meta name="csrf-token" content="([^"]+)"', page)
hdr = {"X-CSRF-Token": m.group(1) if m else "", "Content-Type": "application/json"}

HEAD = ("{ config, lib, pkgs, ... }:\n\n{\n  imports = [ ./hardware-configuration.nix ];\n"
        "  boot.loader.systemd-boot.enable = true;\n")
TAIL = "  networking.hostName = \"nixos\";\n  system.stateVersion = \"26.05\";\n}\n"
HW = "{ ... }:\n{\n  fileSystems.\"/\" = { device = \"/dev/sda1\"; fsType = \"ext4\"; };\n}\n"
ASK_KDE = ('  programs.ssh.askPassword = pkgs.lib.mkForce '
           '"${pkgs.kdePackages.ksshaskpass.out}/bin/ksshaskpass";\n')
IMPORTS = {
    "GNOME + KDE mit SDDM und Abfrage": (
        "  services.xserver.enable = true;\n  services.displayManager.sddm.enable = true;\n"
        "  services.desktopManager.gnome.enable = true;\n"
        "  services.desktopManager.plasma6.enable = true;\n" + ASK_KDE,
        {"desktop_environment": "multi", "desktop_environments": ["gnome", "kde"],
         "display_manager": "sddm", "ssh_askpass": "kde"}),
    "i3 + Sway, LightDM aus": (
        "  services.xserver.enable = true;\n"
        "  services.xserver.displayManager.lightdm.enable = false;\n"
        "  services.xserver.windowManager.i3.enable = true;\n  programs.sway.enable = true;\n",
        {"desktop_environment": "multi", "desktop_environments": ["i3", "sway"],
         "display_manager": ""}),
    "COSMIC + Hyprland": (
        "  services.displayManager.cosmic-greeter.enable = true;\n"
        "  services.desktopManager.cosmic.enable = true;\n  programs.hyprland.enable = true;\n",
        {"desktop_environment": "multi", "desktop_environments": ["cosmic", "hyprland"],
         "display_manager": "cosmic"}),
    "Cinnamon allein": (
        "  services.xserver.enable = true;\n"
        "  services.xserver.displayManager.lightdm.enable = true;\n"
        "  services.xserver.desktopManager.cinnamon.enable = true;\n",
        {"desktop_environment": "cinnamon"}),
    "GNOME + KDE, fremde askPassword-Zeile": (
        "  services.xserver.enable = true;\n  services.displayManager.gdm.enable = true;\n"
        "  services.desktopManager.gnome.enable = true;\n"
        "  services.desktopManager.plasma6.enable = true;\n"
        "  programs.ssh.askPassword = \"/run/current-system/sw/bin/my-askpass\";\n",
        {"desktop_environment": "multi", "display_manager": "gdm"}),
    # 2026-12-16 (VM test): one desktop with another login screen or none.
    "XFCE allein, LightDM aus": (
        "  services.xserver.enable = true;\n"
        "  services.xserver.displayManager.lightdm.enable = false;\n"
        "  services.xserver.desktopManager.xfce.enable = true;\n",
        {"desktop_environment": "multi", "desktop_environments": ["xfce"],
         "display_manager": ""}),
    "XFCE allein mit SDDM": (
        "  services.xserver.enable = true;\n  services.displayManager.sddm.enable = true;\n"
        "  services.xserver.desktopManager.xfce.enable = true;\n",
        {"desktop_environment": "multi", "desktop_environments": ["xfce"],
         "display_manager": "sddm"}),
    "i3 allein mit LightDM": (
        "  services.xserver.enable = true;\n"
        "  services.xserver.displayManager.lightdm.enable = true;\n"
        "  services.xserver.windowManager.i3.enable = true;\n",
        {"desktop_environment": "multi", "desktop_environments": ["i3"],
         "display_manager": "lightdm"}),
    # The single choice would add the LightDM line: the Gegenprobe keeps the
    # lines as they are (unchanged behaviour, only the file matters).
    "XFCE allein ohne Anmeldezeile": (
        "  services.xserver.enable = true;\n"
        "  services.xserver.desktopManager.xfce.enable = true;\n",
        {}),
    "COSMIC allein ohne Greeter": (
        "  services.desktopManager.cosmic.enable = true;\n",
        {"desktop_environment": "multi", "desktop_environments": ["cosmic"],
         "display_manager": ""}),
    "Sway + Hyprland mit zwei Anmeldebildschirmen": (
        "  services.displayManager.gdm.enable = true;\n"
        "  services.displayManager.sddm.enable = true;\n"
        "  programs.sway.enable = true;\n  programs.hyprland.enable = true;\n",
        {}),
}
for label, (body, want) in IMPORTS.items():
    for p in cfg.rglob("*"):
        if p.is_file() and p.suffix in (".nix", ".zip"):
            p.unlink()
    src = Path(tempfile.mkdtemp(prefix="nico-src-"))
    text = HEAD + body + TAIL
    (src / "configuration.nix").write_text(text, encoding="utf-8")
    (src / "hardware-configuration.nix").write_text(HW, encoding="utf-8")
    r = client.post("/api/import/run", headers=hdr, data=json.dumps(
        {"config_path": str(src / "configuration.nix"), "confirmed": True, "edit_mode": "p"}))
    check(f"{label}: Import erfolgreich", r.status_code == 200 and r.get_json().get("success"),
          r.get_json())
    written = (cfg / "configuration.nix").read_text(encoding="utf-8")
    diff = fidelity.compare(text, written)
    check(f"{label}: Datei sagt dasselbe", not diff, diff)
    d = client.get("/api/parse/co?path=configuration.nix").get_json()
    got = {k: d.get(k) for k in want}
    check(f"{label}: Felder {want}", got == want, got)
    if want.get("desktop_environment") == "multi":
        check(f"{label}: #f4", core.get_file_format(written) == 4, core.get_file_format(written))
    form = {**config_manager.load_config(str(cfg)), **d}
    form.pop("_base", None)
    config_manager.save_config(str(cfg), form)
    again = (cfg / "configuration.nix").read_text(encoding="utf-8")
    diff = fidelity.compare(text, again)
    check(f"{label}: erneutes Speichern ändert nichts", not diff, diff)

# ── 4. Validator ─────────────────────────────────────────────────────────────
print("4. Validator desktop_ssh_askpass")
G = "  services.desktopManager.gnome.enable = true;\n"
K = "  services.desktopManager.plasma6.enable = true;\n"
CASES = {
    "GNOME + KDE ohne Abfrage": (G + K, True),
    "GNOME (alter Pfad) + KDE": ("  services.xserver.desktopManager.gnome.enable = true;\n" + K, True),
    "GNOME + KDE mit Abfrage aus dem Panel": (G + K + ASK_KDE, False),
    "GNOME + KDE mit eigener Zeile": (G + K + '  programs.ssh.askPassword = "/x";\n', False),
    "GNOME + KDE, Abfrage in Blockform": (G + K + '  programs.ssh = { askPassword = "/x"; };\n',
                                          False),
    "GNOME allein": (G, False),
    "KDE + Sway": (K + "  programs.sway.enable = true;\n", False),
    "GNOME + KDE aus": (G + "  services.desktopManager.plasma6.enable = false;\n", False),
}
for label, (body, expect) in CASES.items():
    d = Path(tempfile.mkdtemp(prefix="nico-val-"))
    (d / "configuration.nix").write_text("{ pkgs, ... }:\n{\n" + body + "}\n", encoding="utf-8")
    found = validator._rule_desktop_ssh_askpass(str(d), {}, False)
    if expect:
        check(f"{label}: Fehler", len(found) == 1 and found[0].severity == "error", found)
    else:
        check(f"{label}: nichts", not found, found)
check("Regel steht im Katalog und hat eine Funktion",
      "desktop_ssh_askpass" in validator.RULE_MAP
      and "desktop_ssh_askpass" in validator._RULE_FNS)

# ── 5. Oberfläche ────────────────────────────────────────────────────────────
print("5. form.js / index.html")
js = (ROOT / "nico" / "static" / "js" / "form.js").read_text(encoding="utf-8")
m = re.search(r"const DE_DEFAULT_DM = (\{[^}]*\});", js)
js_map = dict(re.findall(r"(\w+):\s*'(\w+)'", m.group(1))) if m else None
check("form.js DE_DEFAULT_DM = generator.DE_DEFAULT_DM", js_map == generator.DE_DEFAULT_DM,
      js_map)
html = (ROOT / "nico" / "templates" / "index.html").read_text(encoding="utf-8")
sel = re.search(r'<select id="desktop_environment".*?</select>', html, re.S).group(0)
opts = re.findall(r'<option value="(\w+)"', sel)
check("Auswahl: Keins, jede Umgebung, Mehrere",
      opts == ["none", *generator.DE_ORDER, "multi"], opts)
boxes = re.findall(r'class="de-check" value="(\w+)"', html)
check("Häkchen-Liste = DE_ORDER", boxes == list(generator.DE_ORDER), boxes)
dm = re.search(r'<select id="display_manager".*?</select>', html, re.S).group(0)
dms = re.findall(r'<option value="(\w*)"', dm)
check("Anmeldebildschirme = DM_LINE + Keiner", dms == [*generator.DM_LINE, ""], dms)

print("\n" + ("ALLE PRÜFUNGEN BESTANDEN" if not fails else f"FEHLGESCHLAGEN: {fails}"))
sys.exit(1 if fails else 0)
