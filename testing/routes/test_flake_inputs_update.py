#!/usr/bin/env python3
"""Nur einzelne Flake-Eingänge aktualisieren (2026-12-06).

Anlass: Gittyup baut mit dem aktuellen nixpkgs nicht, „Flake aktualisieren“
holt aber immer alle Eingänge – ein Update nur von solidcraft war aus NiCo
heraus nicht möglich (manifest.md, Idee vom 2026-11-29). Jetzt bietet der
Rebuild-Dialog unter „Weitere Optionen“ die Eingänge aus flake.lock einzeln
an; die Auswahl gilt nur für diesen Lauf.

Geprüft wird:
  1. prebuild.flake_inputs: Wurzel-Eingänge aus flake.lock, ohne follows,
     leer ohne flake.lock, bei kaputter Datei und bei einem Link nach außen
  2. prebuild.pick_inputs: leer = alle, alle angehakt = alle, unbekannte
     Namen und falsche Typen werden als Ganzes abgelehnt
  3. Befehle: nix flake update <a> <b>, dry-build mit --update-input je
     Eingang und --no-write-lock-file, ohne Auswahl wie bisher
  4. Route /api/rebuild/flake-inputs
  5. Terminal-Skript (Start abgefangen) mit Auswahl, ohne Auswahl, und
     ERR_FLAKE_INPUT_UNKNOWN bei /open-terminal, /start und /precheck
  6. App-Setting rebuild_more_open: Vorgabe aus, nur bool wird gespeichert
  7. Sprachschlüssel in allen sieben Sprachen

Lauf: nix-shell shell.nix --run "python testing/routes/test_flake_inputs_update.py"
"""
import json
import os
import re
import subprocess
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
(cfg / "config.json").write_text(json.dumps({"hosts_dir": "hosts"}), encoding="utf-8")
(cfg / "configuration.nix").write_text("{ ... }: { }\n", encoding="utf-8")

from nico import config_manager, prebuild, server  # noqa: E402
from nico.routes import rebuild as rb  # noqa: E402

fails = []


def check(label, cond, got=None):
    print(("  OK   " if cond else "  FAIL ") + label
          + ("" if cond or got is None else f"  (war: {got})"))
    if not cond:
        fails.append(label)


LOCK = {
    "nodes": {
        "home-manager": {"inputs": {"nixpkgs": ["nixpkgs"]}, "locked": {"rev": "a"}},
        "nixpkgs": {"locked": {"rev": "b", "lastModified": 1796087880}},
        "solidcraft": {"locked": {"rev": "c", "lastModified": 1796316197}},
        "root": {"inputs": {"home-manager": "home-manager", "nixpkgs": "nixpkgs",
                            "solidcraft": "solidcraft", "pkgs2": ["nixpkgs"]}},
    },
    "root": "root",
    "version": 7,
}
lock = cfg / "flake.lock"

# ── 1. flake_inputs ──────────────────────────────────────────────────────────
print("1. Eingänge aus flake.lock")
check("ohne flake.lock: leer", prebuild.flake_inputs(str(cfg)) == [])
lock.write_text("{kaputt", encoding="utf-8")
check("kaputte flake.lock: leer", prebuild.flake_inputs(str(cfg)) == [])
lock.write_text(json.dumps(LOCK), encoding="utf-8")
got = prebuild.flake_inputs(str(cfg))
check("Wurzel-Eingänge sortiert, follows weggelassen",
      got == ["home-manager", "nixpkgs", "solidcraft"], got)
outside = Path(tempfile.mkdtemp(prefix="nico-out-")) / "flake.lock"
outside.write_text(json.dumps(LOCK), encoding="utf-8")
lock.unlink()
lock.symlink_to(outside)
check("Link nach außen: leer", prebuild.flake_inputs(str(cfg)) == [])
lock.unlink()
lock.write_text(json.dumps(LOCK), encoding="utf-8")

# ── 2. pick_inputs ───────────────────────────────────────────────────────────
print("2. Auswahl prüfen")
d = str(cfg)
check("nichts gesendet = alle", prebuild.pick_inputs(d, None) == ([], None))
check("leere Liste = alle", prebuild.pick_inputs(d, []) == ([], None))
check("einer", prebuild.pick_inputs(d, ["solidcraft"]) == (["solidcraft"], None))
check("doppelt und unsortiert",
      prebuild.pick_inputs(d, ["solidcraft", "nixpkgs", "solidcraft"]) == (["nixpkgs", "solidcraft"], None))
check("alle angehakt = alle",
      prebuild.pick_inputs(d, ["nixpkgs", "home-manager", "solidcraft"]) == ([], None))
check("unbekannt: abgelehnt",
      prebuild.pick_inputs(d, ["solidcraft", "evil; rm -rf /"]) == ([], "ERR_FLAKE_INPUT_UNKNOWN"))
check("follows-Eingang: abgelehnt",
      prebuild.pick_inputs(d, ["pkgs2"]) == ([], "ERR_FLAKE_INPUT_UNKNOWN"))
check("kein Array: abgelehnt", prebuild.pick_inputs(d, "nixpkgs")[1] == "ERR_FLAKE_INPUT_UNKNOWN")
check("Zahl im Array: abgelehnt", prebuild.pick_inputs(d, [1])[1] == "ERR_FLAKE_INPUT_UNKNOWN")

# ── 3. Befehle ───────────────────────────────────────────────────────────────
print("3. Befehle")
check("flake update alle", prebuild.flake_update_cmd([]) == ["nix", "flake", "update"])
check("flake update einzeln",
      prebuild.flake_update_cmd(["nixpkgs", "solidcraft"]) == ["nix", "flake", "update", "nixpkgs", "solidcraft"])
cmd = prebuild.dry_build_cmd(d, True, ".#h", True, ["nixpkgs", "solidcraft"])
check("dry-build einzeln",
      cmd == ["nixos-rebuild", "dry-build", "--flake", ".#h", "--update-input", "nixpkgs",
              "--update-input", "solidcraft", "--no-write-lock-file"], cmd)
cmd = prebuild.dry_build_cmd(d, True, ".#h", True, [])
check("dry-build alle wie bisher",
      cmd == ["nixos-rebuild", "dry-build", "--flake", ".#h", "--recreate-lock-file", "--no-write-lock-file"], cmd)
cmd = prebuild.dry_build_cmd(d, True, ".#h", False, ["nixpkgs"])
check("ohne Update keine Eingänge", cmd == ["nixos-rebuild", "dry-build", "--flake", ".#h"], cmd)

# ── 4./5. Routen ─────────────────────────────────────────────────────────────
app = server.create_app()
c = app.test_client()
page = c.get("/").get_data(as_text=True)
csrf = re.search(r'<meta name="csrf-token" content="([^"]+)"', page).group(1)
H = {"X-CSRF-Token": csrf, "Content-Type": "application/json"}

print("4. Route flake-inputs")
r = c.get("/api/rebuild/flake-inputs")
check("ohne flake.nix: leer", r.get_json() == {"inputs": [], "modified": {}}, r.get_json())
(cfg / "flake.nix").write_text("{ outputs = { ... }: { }; }\n", encoding="utf-8")
r = c.get("/api/rebuild/flake-inputs")
d = r.get_json() or {}
check("mit flake.nix: Liste", d.get("inputs") == ["home-manager", "nixpkgs", "solidcraft"], d)
check("Datum je Eingang aus flake.lock (ohne Feld: weggelassen)",
      d.get("modified") == {"nixpkgs": 1796087880, "solidcraft": 1796316197}, d.get("modified"))

print("5. Terminal-Skript und Ablehnung")
rb.switch_unit_busy = lambda: False
scripts = []


class _FakePopen:
    def __init__(self, cmd, *a, **kw):
        path = cmd[-1].split()[-1]
        scripts.append(Path(path).read_text(encoding="utf-8"))

    def poll(self):
        return None


real_popen = subprocess.Popen
real_watch = rb._terminal_watch
subprocess.Popen = _FakePopen
rb._terminal_watch = lambda *a, **kw: None
_post = c.post


def _post_released(*a, **kw):
    # The fake watcher never ends the reservation a started terminal holds;
    # free it after each start. A refused call has released it already.
    r = _post(*a, **kw)
    if r.status_code == 200:
        rb.release()
    return r


try:
    r = _post_released("/api/rebuild/open-terminal", headers=H,
               json={"mode": "switch", "hostname": "h", "update_flake": True,
                     "update_inputs": ["solidcraft"]})
    check("Terminal mit Auswahl: gestartet", r.status_code == 200, (r.status_code, r.get_json()))
    s = scripts[-1] if scripts else ""
    check("Skript: nix flake update solidcraft", "nix flake update solidcraft" in s, s[-400:])
    r = _post_released("/api/rebuild/open-terminal", headers=H,
               json={"mode": "switch", "hostname": "h", "update_flake": True,
                     "shutdown_after": True, "update_inputs": ["solidcraft", "nixpkgs"]})
    s = scripts[-1] if scripts else ""
    check("Skript mit Herunterfahren: if nix flake update nixpkgs solidcraft",
          "if nix flake update nixpkgs solidcraft; then" in s, s[-400:])
    r = _post_released("/api/rebuild/open-terminal", headers=H,
               json={"mode": "switch", "hostname": "h", "update_flake": True})
    s = scripts[-1] if scripts else ""
    check("Skript ohne Auswahl: alle", re.search(r"^nix flake update$", s, re.M) is not None, s[-400:])
    n = len(scripts)
    r = _post_released("/api/rebuild/open-terminal", headers=H,
               json={"mode": "switch", "hostname": "h", "update_flake": True,
                     "update_inputs": ["gibtsnicht"]})
    check("Terminal: unbekannt abgelehnt",
          r.status_code == 400 and r.get_json().get("error") == "ERR_FLAKE_INPUT_UNKNOWN",
          (r.status_code, r.get_json()))
    check("Terminal: nichts gestartet", len(scripts) == n)
finally:
    subprocess.Popen = real_popen
    rb._terminal_watch = real_watch

r = c.post("/api/rebuild/start", headers=H,
           json={"mode": "switch", "hostname": "h", "update_flake": True,
                 "update_inputs": ["gibtsnicht"]})
check("Start: unbekannt abgelehnt",
      r.status_code == 400 and r.get_json().get("error") == "ERR_FLAKE_INPUT_UNKNOWN",
      (r.status_code, r.get_json()))
config_manager.save_app_settings({"prefetch_dry_run": True})
r = c.post("/api/rebuild/precheck", headers=H,
           json={"hostname": "h", "update_flake": True, "update_inputs": ["gibtsnicht"]})
check("Vorab-Analyse: unbekannt abgelehnt",
      r.status_code == 400 and r.get_json().get("error") == "ERR_FLAKE_INPUT_UNKNOWN",
      (r.status_code, r.get_json()))

# ── 6. App-Setting ───────────────────────────────────────────────────────────
print("6. rebuild_more_open")
check("Vorgabe aus", config_manager.get_app_settings().get("rebuild_more_open") is False)
c.patch("/api/app/settings", headers=H, json={"rebuild_more_open": "ja"})
check("kein bool: nicht gespeichert", config_manager.get_app_settings().get("rebuild_more_open") is False)
c.patch("/api/app/settings", headers=H, json={"rebuild_more_open": True})
check("true gespeichert", config_manager.get_app_settings().get("rebuild_more_open") is True)

# ── 7. Sprachen ──────────────────────────────────────────────────────────────
print("7. Sprachschlüssel")
KEYS = ["rebuild.moreOptions", "rebuild.safeLine", "rebuild.optInputs", "rebuild.inputsAll",
        "rebuild.inputsSome", "rebuild.inputsNone", "errors.ERR_FLAKE_INPUT_UNKNOWN"]
for p in sorted((ROOT / "nico" / "static" / "lang").glob("*.json")):
    data = json.loads(p.read_text(encoding="utf-8"))
    missing = [k for k in KEYS if not data.get(k) or data[k] == "__TODO__"]
    check(f"{p.stem}: alle Schlüssel", not missing, missing)

print()
if fails:
    print("FEHLGESCHLAGEN:", fails)
    sys.exit(1)
print("ALLE PRÜFUNGEN BESTANDEN")
