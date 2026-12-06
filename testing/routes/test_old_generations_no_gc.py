#!/usr/bin/env python3
"""Validator-Regel old_generations_no_gc (Martin, 2026-12-06).

Hinweis, wenn auf diesem Rechner Systemstände älter als 30 Tage liegen und
in der geschriebenen Config kein automatisches Aufräumen (nix.gc.automatic)
eingeschaltet ist. Ein eigenes Aufräumwerkzeug wäre doppelt – den Schalter
gibt es im Formular (Nix & System → Automatische Garbage Collection).

Geprüft wird:
  1. alte Stände, kein nix.gc → Hinweis mit Anzahl und ältestem Datum
  2. nur junge Stände → nichts
  3. nix.gc.automatic = true aus dem Formular → nichts
  4. … in einem Nix-Brick (Punkt-Schreibweise) → nichts
  5. … in einem deaktivierten Brick oder auskommentiert → zählt nicht
  6. anderer Host als dieser Rechner → nichts
  7. ohne Freigabe read_host_generations: übersprungen, ein Hinweis mit
     eigenem Schlüssel; mit Freigabe läuft die Regel
  8. Texte in allen sieben Sprachen

Lauf: nix-shell shell.nix --run "python testing/routes/test_old_generations_no_gc.py"
"""
import json, os, sys, tempfile
from datetime import datetime, timedelta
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
(cfg / "config.json").write_text(json.dumps({"hosts_dir": "hosts"}), encoding="utf-8")

from nico import config_manager, validator as v  # noqa: E402
from nico.generations import Generation  # noqa: E402

fails = []
def check(label, cond, got=None):
    print(("  OK   " if cond else "  FAIL ") + label + ("" if cond or got is None else f"  (war: {got})"))
    if not cond: fails.append(label)

NOW = datetime(2026, 12, 6, 12, 0)

def gen(n, days_ago):
    return Generation(number=n, date=(NOW - timedelta(days=days_ago)).strftime("%Y-%m-%d %H:%M"),
                      nixos_version="", kernel="", running=False, booted=False, default=False)

OLD = [gen(10, 1), gen(9, 20), gen(8, 45), gen(7, 90)]
YOUNG = [gen(10, 1), gen(9, 10)]

def conf(text):
    (cfg / "configuration.nix").write_text(text, encoding="utf-8")

def rule(gens, host=None):
    return v._rule_old_generations_no_gc(str(cfg), {}, False, host, _generations=gens, _now=NOW)

print("1. Alte Stände, kein Aufräumen")
conf("{ ... }: { networking.hostName = \"x\"; }\n")
f = rule(OLD)
check("ein Hinweis", len(f) == 1 and f[0].severity == "info", f)
check("Anzahl 2 (älter als 30 Tage), Grenze 30", f and f[0].params == [2, 30], f and f[0].params)
check("ältestes Datum", f and f[0].detail_params == [(NOW - timedelta(days=90)).strftime("%Y-%m-%d")],
      f and f[0].detail_params)

print("2. Nur junge Stände")
check("nichts", rule(YOUNG) == [])

print("3. nix.gc aus dem Formular")
conf("{ ... }: {\n  nix.gc = {\n    automatic = true;\n    dates = \"weekly\";\n  };\n}\n")
check("nichts", rule(OLD) == [])

print("4. nix.gc im Nix-Brick")
conf("{ ... }: {\n# <brick: NIXS / #1 gc>\n  nix.gc.automatic = true;\n# </brick: gc>\n}\n")
check("nichts", rule(OLD) == [])

print("5. Deaktiviert oder auskommentiert zählt nicht")
conf("{ ... }: {\n# <brick: NIXS / #1 gc inactive>\n#   nix.gc.automatic = true;\n# </brick: gc>\n"
     "  # nix.gc.automatic = true;\n  nix.gc.automatic = false;\n}\n")
check("Hinweis kommt", len(rule(OLD)) == 1)

print("6. Anderer Host")
check("nichts", rule(OLD, host=(v.running_host() or "dieser") + "-anders") == [])

print("7. Freigabe")
conf("{ ... }: { }\n")
config_manager.save_app_settings({"read_host_generations": False})
res = v.run_validation(str(cfg), {"old_generations_no_gc": True}, {})
mine = [r for r in res if r["rule_id"] == "old_generations_no_gc"]
off = [r for r in res if r["rule_id"] == "host_read_off"
       and r["message_key"] == "validator.f.host_read_off_generations"]
check("ohne Freigabe: Regel übersprungen", not mine, mine)
check("… und genau ein Hinweis mit eigenem Schlüssel", len(off) == 1, [r["message_key"] for r in res])
config_manager.save_app_settings({"read_host_generations": True})
res = v.run_validation(str(cfg), {"old_generations_no_gc": True}, {})
check("mit Freigabe: kein Übersprungen-Hinweis dafür",
      not [r for r in res if r["message_key"] == "validator.f.host_read_off_generations"],
      [r["message_key"] for r in res])
check("Regel ist registriert", "old_generations_no_gc" in v.RULE_MAP and
      v.RULE_MAP["old_generations_no_gc"].reads == "read_host_generations")

print("8. Texte")
KEYS = ["validator.rule.old_generations_no_gc.label", "validator.rule.old_generations_no_gc.desc",
        "validator.f.old_generations_no_gc", "validator.d.old_generations_no_gc",
        "validator.f.host_read_off_generations"]
for p in sorted((ROOT / "nico" / "static" / "lang").glob("*.json")):
    d = json.loads(p.read_text(encoding="utf-8"))
    missing = [k for k in KEYS if not d.get(k)]
    check(f"{p.stem}: alle Schlüssel", not missing, missing)
admin = (ROOT / "nico" / "static" / "js" / "admin.js").read_text(encoding="utf-8")
check("Knopf gibt die Systemstände frei", "validator.f.host_read_off_generations" in admin
      and "'read_host_generations'" in admin)

print()
if fails:
    print("FEHLGESCHLAGEN:", fails)
    sys.exit(1)
print("ALLE PRÜFUNGEN BESTANDEN")
