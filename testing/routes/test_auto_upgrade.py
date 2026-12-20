#!/usr/bin/env python3
"""Updates vom Remote-Repository, Panel-Teil (manifest 0.31.0, Teil 2a).

Entscheidung Martin 2026-12-20: NiCo Tray holt bei der Anmeldung und startet
nixos-upgrade.service; das Panel schreibt den Dienst ohne Zeitplan, Standard
boot, dazu „jetzt umstellen“ (nico-activate) und die polkit-Regel.

1. Generator: aus = nichts; boot/switch; Flake = /etc/nixos ohne #host,
   upgrade = false; ohne Passwort-Schalter keine Regel.
2. Einlesen über die echte Import-Route: NiCos Form wird Formular, nichts
   bleibt als Nix-Brick, nichts doppelt.
3. Fremde Formen bleiben Nix-Brix: Zeitplan (ohne Timer-Zeile), dates,
   allowReboot – sonst schaltete NiCo ein nächtliches Update still ab.
4. Auswertung gegen nixpkgs: Timer gesperrt, Dienst baut /etc/nixos ohne
   --upgrade, nico-activate und die Regeldatei sind da.
5. Was fehlt (/etc/nixos, Remote) – Modul und Route.

Lauf: nix-shell shell.nix --run "python testing/routes/test_auto_upgrade.py"
"""
import json, os, re, shutil, subprocess, sys, tempfile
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

from nico import autoupgrade, generator, importer, server  # noqa: E402
from nico.brix import strip_brick_blocks  # noqa: E402

fails = []
def check(label, cond, got=None):
    print(("  OK   " if cond else "  FAIL ") + label + ("" if cond or got is None else f"  (war: {got})"))
    if not cond: fails.append(label)

client = server.create_app().test_client()
page = client.get("/").get_data(as_text=True)
csrf = re.search(r'<meta name="csrf-token" content="([^"]+)"', page).group(1)
H = {"X-CSRF-Token": csrf, "Content-Type": "application/json"}

def gen(**kw):
    d = {"hostname": "box"}
    d.update(kw)
    return generator.generate_configuration_nix(d)

def mod(body):
    return "{ config, pkgs, ... }:\n{\n" + body + "}\n"

def imported(body):
    r = client.post("/api/import/run", headers=H, data=json.dumps(
        {"confirmed": True, "files": [{"path": "configuration.nix", "content": mod(body)}]}))
    d = r.get_json(silent=True) or {}
    assert r.status_code == 200 and d.get("success"), d
    return (cfg / "configuration.nix").read_text(encoding="utf-8")

def form(text):
    return importer.parse_config(strip_brick_blocks(text))

def body_of(text):
    """The lines between the opening and the closing brace of the module."""
    return text[text.index("{\n", text.index(":")) + 2: text.rindex("}")]


print("1. Generator")
off = gen()
check("aus: kein autoUpgrade", "autoUpgrade" not in off and "nico-activate" not in off)
t = gen(auto_upgrade=True)
check("Standard boot", 'operation = "boot";' in t, t)
check("kein Zeitplan", "systemd.timers.nixos-upgrade.enable = false;" in t)
check("ohne Flake: kein flake =", "flake =" not in t and "upgrade = false" not in t)
check("boot: nico-activate", "systemd.services.nico-activate" in t
      and "/nix/var/nix/profiles/system/bin/switch-to-configuration switch" in t)
check("Passwort-Schalter Standard an: Regeldatei", 'rules.d/50-nico-upgrade.rules".text' in t)
check("Regel nur start und nur die zwei Dienste",
      'action.lookup("verb") == "start"' in t and '"nixos-upgrade.service"' in t
      and '"nico-activate.service"' in t and 'isInGroup("wheel")' in t)
check("Git-Einstellung nur im Dienst (Laptop-Test 2026-12-20)", 'systemd.services.nixos-upgrade.environment.XDG_CONFIG_HOME = "${pkgs.writeTextDir "git/config" "[safe]\\n\\tdirectory = *\\n"}";' in t, t)
check("läuft nur mit /etc/nixos/config.json",
      'systemd.services.nixos-upgrade.unitConfig.ConditionPathExists = "/etc/nixos/config.json";' in t)
check("nicht security.polkit.extraConfig", "security.polkit.extraConfig" not in t)
tf = gen(auto_upgrade=True, _flake_mode=True, auto_upgrade_operation="switch",
         auto_upgrade_nopass=False)
check("Flake: /etc/nixos ohne #host", 'flake = "/etc/nixos";' in tf and "#" not in
      tf[tf.index("system.autoUpgrade"):tf.index("};", tf.index("system.autoUpgrade"))])
check("Flake: upgrade = false", "upgrade = false;" in tf)
check("switch: kein nico-activate", "nico-activate" not in tf)
check("Schalter aus: keine Regel", "polkit" not in tf)
th = generator.generate_host_nix({"auto_upgrade": True}, "laptop")
check("Host-Datei: immer Flake-Form (Laptop-Test 2026-12-20)",
      'flake = "/etc/nixos";' in th and "upgrade = false;" in th, th)
check("Host-Datei: liest sich zurück", importer.parse_config(strip_brick_blocks(th)).get("auto_upgrade") is True)
check("fremder Wert wird boot", 'operation = "boot";' in gen(auto_upgrade=True,
                                                             auto_upgrade_operation="reboot"))


print("\n2. Einlesen: NiCos eigene Form wird Formular")
for label, kw in [("boot + Regel", {}),
                  ("switch ohne Regel", {"auto_upgrade_operation": "switch",
                                         "auto_upgrade_nopass": False})]:
    src = body_of(gen(auto_upgrade=True, **kw))
    out = imported(src)
    f = form(out)
    check(f"{label}: Schalter an", f.get("auto_upgrade") is True, f.get("auto_upgrade"))
    check(f"{label}: Art", f.get("auto_upgrade_operation") == kw.get("auto_upgrade_operation", "boot"),
          f.get("auto_upgrade_operation"))
    check(f"{label}: Passwort-Schalter", f.get("auto_upgrade_nopass") is kw.get("auto_upgrade_nopass", True),
          f.get("auto_upgrade_nopass"))
    check(f"{label}: kein Nix-Brick", "<brick:" not in out, out)
    check(f"{label}: nichts doppelt", not importer.duplicate_leaf_paths(out),
          importer.duplicate_leaf_paths(out))
    check(f"{label}: Datei schreibt dasselbe", out.count("system.autoUpgrade") == 1
          and out.count("nixos-upgrade.enable = false") == 1)


print("\n2b. Speichern einer Host-Datei über die Route (Flake-Config)")
(cfg / "flake.nix").write_text('{\n  outputs = { self, nixpkgs }: { };\n}\n', encoding="utf-8")
(cfg / "hosts" / "laptop").mkdir(parents=True, exist_ok=True)
hfile = cfg / "hosts" / "laptop" / "default.nix"
hfile.write_text(generator.generate_host_nix({"hostname": "laptop"}, "laptop"), encoding="utf-8")
from nico import config_manager  # noqa: E402
config_manager.save_host_config(str(cfg), "laptop", {"hostname": "laptop", "auto_upgrade": True})
htext = hfile.read_text(encoding="utf-8")
check("Host-Datei: flake = /etc/nixos geschrieben", 'flake = "/etc/nixos";' in htext, htext)
check("Host-Datei: kein Channel-Update", "upgrade = false;" in htext, htext)
(cfg / "flake.nix").unlink()

print("\n3. Fremde Formen bleiben Nix-Brix")
for label, body in [
        ("nächtliches Update ohne Timer-Zeile",
         '  system.autoUpgrade = {\n    enable = true;\n    operation = "boot";\n  };\n'),
        ("mit dates",
         '  system.autoUpgrade = {\n    enable = true;\n    operation = "switch";\n'
         '    dates = "weekly";\n  };\n  systemd.timers.nixos-upgrade.enable = false;\n'),
        ("mit allowReboot",
         '  system.autoUpgrade = {\n    enable = true;\n    operation = "boot";\n'
         '    allowReboot = true;\n  };\n  systemd.timers.nixos-upgrade.enable = false;\n'),
        ("fremdes Flake-Ziel",
         '  system.autoUpgrade = {\n    enable = true;\n    flake = "github:x/y";\n'
         '    upgrade = false;\n    operation = "boot";\n  };\n'
         '  systemd.timers.nixos-upgrade.enable = false;\n')]:
    out = imported(body)
    f = form(out)
    check(f"{label}: Schalter aus", not f.get("auto_upgrade"), f.get("auto_upgrade"))
    check(f"{label}: Zeilen bleiben erhalten", "system.autoUpgrade" in out
          and out.count("enable = true") >= 1, out)
    check(f"{label}: nicht doppelt", not importer.duplicate_leaf_paths(out),
          importer.duplicate_leaf_paths(out))


print("\n4. Auswertung gegen nixpkgs")
nixpkgs = ""
if shutil.which("nix-instantiate"):
    r = subprocess.run(["nix-instantiate", "--find-file", "nixpkgs"], capture_output=True, text=True)
    nixpkgs = r.stdout.strip() if r.returncode == 0 else ""
if not nixpkgs:
    print("  (übersprungen: kein <nixpkgs>)")
else:
    work = Path(tempfile.mkdtemp(prefix="nico-au-"))
    (work / "configuration.nix").write_text(gen(auto_upgrade=True, _flake_mode=True), encoding="utf-8")
    expr = f"""
let c = (import {nixpkgs}/nixos/lib/eval-config.nix {{
  system = "x86_64-linux";
  modules = [ {work}/configuration.nix {{
    boot.loader.grub.enable = false;
    fileSystems."/" = {{ device = "/dev/null"; fsType = "ext4"; }};
    system.stateVersion = "24.05";
  }} ];
}}).config; in {{
  timer = c.systemd.units."nixos-upgrade.timer".enable;
  script = c.systemd.services.nixos-upgrade.script;
  act = c.systemd.services.nico-activate.script;
  rules = c.environment.etc."polkit-1/rules.d/50-nico-upgrade.rules".text;
  xdg = c.systemd.services.nixos-upgrade.environment.XDG_CONFIG_HOME;
  cond = c.systemd.services.nixos-upgrade.unitConfig.ConditionPathExists;
  home = c.systemd.services.nixos-upgrade.environment.HOME;
}}"""
    r = subprocess.run(["nix-instantiate", "--eval", "--strict", "--json", "-E", expr],
                       capture_output=True, text=True, timeout=600)
    check("Auswertung läuft", r.returncode == 0, r.stderr[-800:])
    if r.returncode == 0:
        ev = json.loads(r.stdout)
        check("Timer gesperrt", ev["timer"] is False, ev["timer"])
        check("Dienst: boot --refresh --flake /etc/nixos",
              re.search(r"nixos-rebuild boot --refresh --flake /etc/nixos\s*$", ev["script"].strip()),
              ev["script"])
        check("Dienst: kein --upgrade", "--upgrade" not in ev["script"], ev["script"])
        check("nico-activate da", "switch-to-configuration switch" in ev["act"], ev["act"])
        check("Regeldatei da", "polkit.addRule" in ev["rules"], ev["rules"][:200])
        check("Git-Einstellung: Verzeichnis im Store", ev["xdg"].startswith("/nix/store/"), ev["xdg"])
        check("Bedingung im Dienst", ev["cond"] == "/etc/nixos/config.json", ev["cond"])
        check("HOME von nixpkgs bleibt", ev["home"] == "/root", ev["home"])
    shutil.rmtree(work, ignore_errors=True)


print("\n5. Was fehlt")
plain = Path(tempfile.mkdtemp(prefix="nico-au-dir-"))
check("ohne Git: beides", autoupgrade.missing(str(plain)) == ["etc_nixos", "remote"],
      autoupgrade.missing(str(plain)))
subprocess.run(["git", "init", "-q", str(plain)], check=True)
check("Git ohne Remote: remote fehlt", "remote" in autoupgrade.missing(str(plain)))
subprocess.run(["git", "-C", str(plain), "remote", "add", "origin", "https://example.invalid/x.git"],
               check=True)
check("mit Remote: nur /etc/nixos", autoupgrade.missing(str(plain)) == ["etc_nixos"],
      autoupgrade.missing(str(plain)))
link = Path(tempfile.mkdtemp(prefix="nico-au-etc-")) / "nixos"
link.symlink_to(plain)
orig = autoupgrade.ETC_NIXOS
autoupgrade.ETC_NIXOS = link
check("/etc/nixos zeigt hin: nichts fehlt", autoupgrade.missing(str(plain)) == [],
      autoupgrade.missing(str(plain)))
autoupgrade.ETC_NIXOS = orig
r = client.get("/api/autoupgrade/ready")
check("Route liefert die Liste", r.status_code == 200 and "remote" in r.get_json().get("missing", []),
      r.get_json())


print("\n6. Oberfläche")
form_js = (ROOT / "nico/static/js/form.js").read_text(encoding="utf-8")  # outside-config
html = (ROOT / "nico/templates/index.html").read_text(encoding="utf-8")  # outside-config
for key in ("auto_upgrade", "auto_upgrade_operation", "auto_upgrade_nopass"):
    check(f"Formular sammelt {key}", re.search(rf"\b{key}:\s", form_js))
    check(f"Feld {key} im Panel", f'id="{key}"' in html)
check("Passwort-Schalter steht an", re.search(r'id="auto_upgrade_nopass"[^>]*checked', html))

print()
if fails:
    print(f"{len(fails)} Prüfung(en) fehlgeschlagen.")
    sys.exit(1)
print("Alle Prüfungen bestanden.")
