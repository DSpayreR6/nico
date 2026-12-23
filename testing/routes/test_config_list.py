#!/usr/bin/env python3
"""Config-Verwaltung: eigene Config und fremde Configs (Martin, 2026-12-23).

Ein Rechner kennt mehrere Configs; genau eine ist seine eigene, aus ihr wird
er gebaut. Fremde Configs öffnet NiCo für jemand anderen: bearbeiten,
prüfen, hochladen ja – was diesen Rechner betrifft, nein.

Geprüft wird:
  1. Übergang: eine Installation von vorher hat eine Liste mit einem
     Eintrag, und der ist die eigene Config.
  2. „Weitere Config einrichten“: kommt als fremde in die Liste, die eigene
     bleibt, keine Hardware-Datei dieses Rechners.
  3. Sperren bei fremder Config im Server: Rebuild, Terminal-Rebuild,
     Vorprüfung, /etc/nixos anlegen/umstellen/entfernen, Update-Modus.
  4. Validator: Regeln, die diesen Rechner lesen, entfallen mit einem
     Hinweis; bei der eigenen nicht.
  5. Hardware-Frage entfällt bei fremder Config, außer beim Festlegen.
  6. Wechsel: nur gelistete Configs; gesperrt, während etwas läuft.
  7. Entfernen: nicht die eigene, nicht die offene; Dateien bleiben.
  8. Als eigene festlegen: nur mit Freigabe und passender Hardware.
  9. NiCo Tray arbeitet mit der eigenen Config, egal welche offen ist.
 10. Entkoppeln einer fremden Config: zurück zur eigenen, aus der Liste.
 11. Verschieben: Eintrag und Rolle folgen.

Lauf: nix-shell shell.nix --run "python testing/routes/test_config_list.py"
"""
import json, os, re, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

xdg = Path(tempfile.mkdtemp(prefix="nico-xdg-"))
os.environ["XDG_CONFIG_HOME"] = str(xdg)
own = Path(tempfile.mkdtemp(prefix="nico-own-"))
(own / "configuration.nix").write_text("{ ... }: { }\n")
(own / "config.json").write_text("{}", encoding="utf-8")
(xdg / "nico").mkdir(parents=True)
SETTINGS = xdg / "nico" / "settings.json"
SETTINGS.write_text(json.dumps({"nixos_config_dir": str(own), "language": "de",
                                "git_sync": False}), encoding="utf-8")

from nico import config_manager, hardware, server, validator  # noqa: E402
from nico.routes import hardware as hw_routes, rebuild  # noqa: E402
from nico.tray import update as tray_update  # noqa: E402

fails = []
def check(label, cond, got=None):
    print(("  OK   " if cond else "  FAIL ") + label + ("" if cond or got is None else f"  (war: {got})"))
    if not cond: fails.append(label)

client = server.create_app().test_client()
page = client.get("/").get_data(as_text=True)
csrf = re.search(r'<meta name="csrf-token" content="([^"]+)"', page).group(1)
H = {"X-CSRF-Token": csrf, "Content-Type": "application/json"}
def post(url, body=None):
    r = client.post(url, headers=H, data=json.dumps(body or {}))
    return r.status_code, (r.get_json(silent=True) or {})
def get(url):
    r = client.get(url)
    return r.status_code, (r.get_json(silent=True) or {})

print("1. Übergang")
s, r = get("/api/configs")
check("ein Eintrag", len(r.get("configs", [])) == 1, r)
check("er ist eigene und offene", r["configs"][0]["own"] and r["configs"][0]["active"], r)
check("Status: eigene Config", get("/api/status")[1].get("own_config") is True)

print("\n2. Weitere Config einrichten")
other = Path(tempfile.mkdtemp(prefix="nico-other-")) / "oma"
s, r = post("/api/setup", {"nixos_config_dir": str(other), "create_if_missing": True, "add_other": True})
check("eingerichtet", r.get("success") is True, r)
check("keine Hardware-Datei dieses Rechners", r.get("hw_copied") is False
      and not (other / "hardware-configuration.nix").exists(), r)
s, st = get("/api/configs")
check("zwei Einträge", len(st["configs"]) == 2, st)
check("eigene bleibt die eigene", config_manager._norm(st["own"]) == config_manager._norm(str(own)), st)
check("offen ist die neue", config_manager._norm(st["active"]) == config_manager._norm(str(other)), st)
check("Status: fremde Config", get("/api/status")[1].get("own_config") is False)
(other / "configuration.nix").write_text("{ ... }: { }\n")

print("\n3. Sperren bei fremder Config")
for url, body in [("/api/rebuild/start", {"mode": "switch"}),
                  ("/api/rebuild/open-terminal", {"mode": "switch"}),
                  ("/api/rebuild/precheck", {}),
                  ("/api/symlink/create", {}),
                  ("/api/symlink/retarget", {}),
                  ("/api/symlink/remove", {}),
                  ("/api/autoupgrade/mode", {"mode": "auto"})]:
    s, r = post(url, body)
    check(f"{url}: gesperrt", s == 409 and r.get("error") == "ERR_NOT_OWN_CONFIG", (s, r))
s, r = get("/api/autoupgrade/mode")
check("Update-Modus lesen geht", s == 200, (s, r))

print("\n4. Validator")
found = validator.run_validation(str(other), {}, {}, None)
ids = [f["rule_id"] for f in found]
check("Hinweis „Prüfungen dieses Rechners entfallen“", "other_config" in ids, ids)
machine = {r.id for r in validator.ALL_RULES if r.reads or r.host_local}
check("keine Regel, die diesen Rechner liest", not (set(ids) & machine), set(ids) & machine)
found_own = validator.run_validation(str(own), {}, {}, None)
check("eigene Config: kein solcher Hinweis", "other_config" not in [f["rule_id"] for f in found_own])

print("\n5. Hardware-Frage")
d = hw_routes.decision_json(str(other))
check("fremde: nichts gefragt", d.get("not_own") is True and d.get("blocking") is False, d)
d = hw_routes.decision_json(str(other), as_own=True)
check("beim Festlegen: wie für die eigene", not d.get("not_own"), d)

print("\n6. Wechsel")
s, r = post("/api/configs/switch", {"path": "/gibt/es/nicht"})
check("nicht gelistet: abgelehnt", s == 400 and r.get("error") == "ERR_UNKNOWN_CONFIG", (s, r))
busy = rebuild.reserve("rebuild")
s, r = post("/api/configs/switch", {"path": str(own)})
check("während eines Rebuilds gesperrt", s == 409, (s, r))
if busy is None:
    rebuild.release()
s, r = post("/api/configs/switch", {"path": str(own)})
check("zurück zur eigenen", r.get("success") is True and r.get("own") is True, (s, r))
check("Status: eigene", get("/api/status")[1].get("own_config") is True)

print("\n7. Entfernen")
s, r = post("/api/configs/remove", {"path": str(own)})
check("eigene: nicht", s == 409, (s, r))
post("/api/configs/switch", {"path": str(other)})
s, r = post("/api/configs/remove", {"path": str(other)})
check("offene: nicht", s == 409, (s, r))
third = Path(tempfile.mkdtemp(prefix="nico-third-"))
(third / "configuration.nix").write_text("{ ... }: { }\n")
post("/api/setup", {"nixos_config_dir": str(third), "add_other": True})
post("/api/configs/switch", {"path": str(other)})
s, r = post("/api/configs/remove", {"path": str(third)})
check("andere: entfernt", r.get("success") is True and
      len(get("/api/configs")[1]["configs"]) == 2, (s, r))
check("Dateien bleiben", (third / "configuration.nix").is_file())

print("\n8. Als eigene festlegen")
cur = json.loads(SETTINGS.read_text())
s, r = post("/api/configs/make-own")
check("ohne Freigabe: abgelehnt", s == 403, (s, r))
config_manager.save_app_settings({"read_host_hardware": True})
class _D:  # stand-in for hardware.inspect
    def __init__(self, b): self.blocking = b
orig = hardware.inspect
hardware.inspect = lambda d: _D(True)
s, r = post("/api/configs/make-own")
check("Hardware passt nicht: abgelehnt", s == 409 and r.get("error") == "ERR_HARDWARE_NOT_SETTLED", (s, r))
check("eigene unverändert", config_manager._norm(config_manager.own_config_dir())
      == config_manager._norm(str(own)))

print("\n9. NiCo Tray")
check("arbeitet mit der eigenen, obwohl die fremde offen ist",
      config_manager._norm(tray_update.config_dir()) == config_manager._norm(str(own)),
      tray_update.config_dir())

hardware.inspect = lambda d: _D(False)
s, r = post("/api/configs/make-own")
check("Hardware passt: festgelegt", r.get("success") is True
      and config_manager._norm(config_manager.own_config_dir()) == config_manager._norm(str(other)), (s, r))
hardware.inspect = orig
check("die bisherige eigene ist jetzt fremd", any(
    not e["own"] and config_manager._norm(e["path"]) == config_manager._norm(str(own))
    for e in get("/api/configs")[1]["configs"]))
post("/api/configs/switch", {"path": str(own)})
config_manager.register_config(str(own), own=True)   # back as at the start
post("/api/configs/switch", {"path": str(other)})

print("\n10. Entkoppeln einer fremden Config")
s, r = post("/api/config/detach")
check("entkoppelt", r.get("ok") is True, (s, r))
check("zurück zur eigenen, kein Neustart des Assistenten",
      config_manager._norm(config_manager.get_nixos_config_dir() or "") == config_manager._norm(str(own))
      and r.get("restart_setup") is False, r)
check("aus der Liste", len(get("/api/configs")[1]["configs"]) == 1)

print("\n11. Verschieben")
new_place = Path(tempfile.mkdtemp(prefix="nico-move-")) / "neu"
config_manager.replace_config_path(str(own), str(new_place))
st = get("/api/configs")[1]
check("Eintrag folgt", config_manager._norm(st["configs"][0]["path"]) == config_manager._norm(str(new_place)), st)
check("Rolle folgt", config_manager._norm(st["own"]) == config_manager._norm(str(new_place)), st)

print()
if fails:
    print(f"FEHLGESCHLAGEN: {len(fails)}")
    for f in fails:
        print("  -", f)
    sys.exit(1)
print("Alle Prüfungen bestanden.")
