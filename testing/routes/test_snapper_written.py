#!/usr/bin/env python3
"""Snapper-Regeln lesen den geschriebenen Stand (2026-12-06).

Anlass: offene Liste im manifest.md, Punkt 1. `snapper_btrfs` und
`swap_in_snapshot` fragten nur das Formular („Snapper an?“, Liste der
Einträge). Stand Snapper in einem Nix-Brick – typisch nach einem Import –,
schwiegen beide Regeln. Jetzt liest `_snapper_subvolumes` die .nix-Dateien
mit dem Parser (nur aktive Zuweisungen).

Geprüft wird:
  1. Schreibweise des Formulars (verschachtelt) wird gefunden
  2. Snapper nur in einem aktiven Nix-Brick, auch in Punkt-Schreibweise
  3. deaktivierter Brick und auskommentierte Zeile zählen nicht
  4. kein fester Text ("${base}/home") wird ausgelassen
  5. die Host-Datei eines anderen Hosts bleibt draußen
  6. snapper_btrfs meldet einen Mountpoint aus einem Brick (vorher: nichts)
  7. swap_in_snapshot sieht einen Brick (Hinweis „anderer Host“, vorher: nichts)

Lauf: nix-shell shell.nix --run "python testing/routes/test_snapper_written.py"
"""
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

xdg = Path(tempfile.mkdtemp(prefix="nico-xdg-"))
os.environ["XDG_CONFIG_HOME"] = str(xdg)

from nico import validator as v  # noqa: E402

fails = []


def check(label, cond, got=None):
    print(("  OK   " if cond else "  FAIL ") + label
          + ("" if cond or got is None else f"  (war: {got})"))
    if not cond:
        fails.append(label)


def make_cfg(files: dict) -> str:
    cfg = Path(tempfile.mkdtemp(prefix="nico-cfg-"))
    (cfg / "config.json").write_text(json.dumps({"hosts_dir": "hosts"}), encoding="utf-8")
    for rel, text in files.items():
        p = cfg / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    return str(cfg)


NOT_MOUNTED = tempfile.mkdtemp(prefix="nico-snap-")   # exists, is no mountpoint

FORM = f"""{{ config, pkgs, ... }}: {{
  services.snapper.configs.home = {{
    SUBVOLUME = "{NOT_MOUNTED}";
    TIMELINE_CREATE = true;
  }};
}}
"""

BRICK = f"""{{ config, pkgs, ... }}: {{
  networking.hostName = "x";
# <brick: FSYS / #1 snap>
  services.snapper.configs.data.SUBVOLUME = "{NOT_MOUNTED}";
# </brick: snap>
}}
"""

INACTIVE = f"""{{ config, pkgs, ... }}: {{
# <brick: FSYS / #1 snap inactive>
#   services.snapper.configs.data.SUBVOLUME = "{NOT_MOUNTED}";
# </brick: snap>
  # services.snapper.configs.old.SUBVOLUME = "/old";
}}
"""

print("1. Schreibweise des Formulars")
got = v._snapper_subvolumes(make_cfg({"configuration.nix": FORM}))
check("verschachtelt gefunden", got == [{"name": "home", "mountpoint": NOT_MOUNTED}], got)

print("2. Nur im Nix-Brick, Punkt-Schreibweise")
brick_dir = make_cfg({"configuration.nix": BRICK})
got = v._snapper_subvolumes(brick_dir)
check("aus dem Brick gefunden", got == [{"name": "data", "mountpoint": NOT_MOUNTED}], got)

print("3. Deaktiviert und auskommentiert")
got = v._snapper_subvolumes(make_cfg({"configuration.nix": INACTIVE}))
check("nichts gefunden", got == [], got)

print("4. Kein fester Text")
got = v._snapper_subvolumes(make_cfg({"configuration.nix":
    '{ ... }: let base = "/x"; in { services.snapper.configs.h.SUBVOLUME = "${base}/home"; }\n'}))
check("ausgelassen", got == [], got)

print("5. Andere Hosts bleiben draußen")
hosts_dir = make_cfg({
    "configuration.nix": "{ ... }: { }\n",
    "hosts/mine/default.nix": BRICK,
    "hosts/other/default.nix": FORM,
})
got = v._snapper_subvolumes(hosts_dir, "mine")
check("nur der eigene Host", got == [{"name": "data", "mountpoint": NOT_MOUNTED}], got)
got = v._snapper_subvolumes(hosts_dir, "other")
check("anderer Host: dessen Eintrag", got == [{"name": "home", "mountpoint": NOT_MOUNTED}], got)
got = v._snapper_subvolumes(hosts_dir, None)
check("ohne Host (klassische Config): alle Dateien", len(got) == 2, got)

print("6. snapper_btrfs sieht den Brick")
f = v._rule_snapper_btrfs(brick_dir, {}, False, None)
check("Befund: nicht gemountet",
      len(f) == 1 and f[0].message_key == "validator.f.snapper_btrfs.not_mounted",
      [(x.message_key, x.params) for x in f])
missing = make_cfg({"configuration.nix":
    '{ ... }: { services.snapper.configs.x.SUBVOLUME = "/gibt/es/nicht/nico"; }\n'})
f = v._rule_snapper_btrfs(missing, {}, False, None)
check("Befund: Pfad fehlt",
      len(f) == 1 and f[0].message_key == "validator.f.snapper_btrfs.missing",
      [(x.message_key, x.params) for x in f])
f = v._rule_snapper_btrfs(make_cfg({"configuration.nix": INACTIVE}), {"snapper_enable": True}, False, None)
check("deaktiviert: kein Befund, auch wenn das Formular-Feld an wäre", f == [], f)

print("7. swap_in_snapshot sieht den Brick")
other = (v.running_host() or "dieser") + "-nicht"
f = v._rule_swap_in_snapshot(brick_dir, {}, False, other)
check("Hinweis „anderer Host“ statt Schweigen",
      len(f) == 1 and f[0].message_key == "validator.f.swap_in_snapshot.other_host",
      [(x.message_key, x.params) for x in f])

print()
if fails:
    print("FEHLGESCHLAGEN:", fails)
    sys.exit(1)
print("ALLE PRÜFUNGEN BESTANDEN")
