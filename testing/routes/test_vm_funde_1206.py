#!/usr/bin/env python3
"""Funde aus Martins VM-Test vom 2026-12-06.

  1. „Sicherungspunkt (Commit)“ bei unverändertem Stand: git legt nichts an,
     NiCo meldete trotzdem nur Erfolg – in der VM „wurde kein Sicherungspunkt
     angelegt“, weil der Stand seit dem letzten Rebuild schon gesichert war.
     Jetzt nennt die Antwort `unchanged` mit dem vorhandenen Sicherungspunkt;
     für die Basis-Config und für Hosts.
  2. Validator-Regel hm_allowunfree schlug auch bei
     home-manager.useGlobalPkgs = true an und riet zu einer Zeile, die Home
     Manager dann ignoriert. Jetzt schweigt sie in dem Fall (Formularfeld oder
     aktive Zeile, auch im Nix-Brick).

Lauf: nix-shell shell.nix --run "python testing/routes/test_vm_funde_1206.py"
"""
import json, os, re, subprocess, sys, tempfile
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
(cfg / "hosts" / "h1").mkdir(parents=True)

from nico import config_manager, git_manager, server, validator as v  # noqa: E402

fails = []
def check(label, cond, got=None):
    print(("  OK   " if cond else "  FAIL ") + label + ("" if cond or got is None else f"  (war: {got})"))
    if not cond: fails.append(label)

c = server.create_app().test_client()
csrf = re.search(r'<meta name="csrf-token" content="([^"]+)"', c.get("/").get_data(as_text=True)).group(1)
H = {"X-CSRF-Token": csrf, "Content-Type": "application/json"}

def post(url, body):
    r = c.post(url, headers=H, data=json.dumps(body))
    return r.status_code, (r.get_json(silent=True) or {})

print("1. Sicherungspunkt bei unverändertem Stand")
s, r = post("/api/config", dict(config_manager.get_defaults(), hostname="vm", _co_ready=True,
                                _co_path="configuration.nix"))
check("Ausgangslage gespeichert", s == 200, r)
s, r = post("/api/host/h1/config", {"_co_ready": True, "_co_path": "hosts/h1/default.nix", "hostname": "h1"})
check("Host gespeichert", s == 200, r)
ok, _ = git_manager.init_repo(str(cfg))
check("Versionierung eingerichtet", ok)
# init_repo commits everything already – change something first.
s, r = post("/api/config", dict(config_manager.get_defaults(), hostname="vm2", _co_ready=True,
                                _co_path="configuration.nix"))
s, r = post("/api/write", {"label": "erster"})
check("Sicherungspunkt mit Änderung: kein unchanged", s == 200 and "unchanged" not in r, r)
head = git_manager.get_log(str(cfg), 1)[0]
s, r = post("/api/write", {"label": "zweiter"})
u = r.get("unchanged") or {}
check("unverändert: unchanged mit dem vorhandenen Sicherungspunkt",
      s == 200 and u.get("hash") == head["hash"][:7] and u.get("date"), r)
check("kein neuer Eintrag", git_manager.get_log(str(cfg), 1)[0]["hash"] == head["hash"])
s, r = post("/api/host/h1/write", {"label": "host"})
check("Host-Weg: ebenfalls unchanged", s == 200 and (r.get("unchanged") or {}).get("hash"), r)
(cfg / "hosts" / "h1" / "notiz.nix").write_text("{ }\n", encoding="utf-8")
subprocess.run(["git", "add", "-A"], cwd=cfg, capture_output=True)
s, r = post("/api/write", {"label": "dritter"})
check("wieder etwas geändert: kein unchanged", s == 200 and "unchanged" not in r, r)

print("2. hm_allowunfree und useGlobalPkgs")
hm = cfg / "home"
hm.mkdir(exist_ok=True)
(hm / "nico.nix").write_text("{ pkgs, ... }: { home.packages = [ pkgs.hello ]; }\n", encoding="utf-8")
(cfg / "configuration.nix").write_text("{ ... }: { }\n", encoding="utf-8")
f = v._rule_hm_allowunfree(str(cfg), {"allowUnfree": True}, False, None)
check("ohne useGlobalPkgs: Hinweis", len(f) == 1, f)
check("Hinweis nennt useGlobalPkgs als einfacheren Weg", f and "useGlobalPkgs" in f[0].detail, f and f[0].detail)
check("Formularfeld useGlobalPkgs: nichts",
      v._rule_hm_allowunfree(str(cfg), {"allowUnfree": True, "hm_use_global_pkgs": True}, False, None) == [])
(cfg / "configuration.nix").write_text(
    "{ ... }: {\n# <brick: HOME / #1 hm>\n  home-manager.useGlobalPkgs = true;\n# </brick: hm>\n}\n",
    encoding="utf-8")
check("aktive Zeile im Nix-Brick: nichts",
      v._rule_hm_allowunfree(str(cfg), {"allowUnfree": True}, False, None) == [])
(cfg / "configuration.nix").write_text(
    "{ ... }: {\n  # home-manager.useGlobalPkgs = true;\n}\n", encoding="utf-8")
check("auskommentiert zählt nicht: Hinweis",
      len(v._rule_hm_allowunfree(str(cfg), {"allowUnfree": True}, False, None)) == 1)

print("3. Texte")
for p in sorted((ROOT / "nico" / "static" / "lang").glob("*.json")):
    d = json.loads(p.read_text(encoding="utf-8"))
    ok = d.get("write.unchanged") and "useGlobalPkgs" in d.get("validator.d.hm_allowunfree", "") \
        and d.get("summary.colName") and d.get("summary.colBefore") and d.get("summary.colAfter")
    check(f"{p.stem}: Texte", bool(ok))

print()
if fails:
    print("FEHLGESCHLAGEN:", fails)
    sys.exit(1)
print("ALLE PRÜFUNGEN BESTANDEN")
