#!/usr/bin/env python3
"""Log-Archiv (manifest 0.31.0, Teil 1; Martin 2026-12-20).

Bisher überschrieb jeder Rebuild das eine nixos-rebuild.log, und
geschrieben wurde es nur bei Fehlschlag oder mit „Rebuild-Log immer
schreiben“. Jetzt hinterlässt jeder Rebuild sein Log in ~/.cache/nico/logs/,
die letzten 10 bleiben (nico/rebuildlog.py).

  1. Name: Datum, Uhrzeit, Modus, Host (nur Flake), Ergebnis; Host und Modus
     geprüft, zwei Läufe in einer Sekunde überschreiben sich nicht
  2. Liste neueste zuerst, nur eigene Namen; nach 12 Läufen bleiben 10
  3. Das alte nixos-rebuild.log wandert einmal als ältester Eintrag hinein
  4. Routen: /api/rebuild/logs, /api/rebuild/log?name=…, ohne Namen das
     neueste; fremde Namen (../, Symlink) abgelehnt
  5. Der Rebuild schreibt jeden Lauf ins Archiv, die Einstellung
     rebuild_log ist weg

Lauf: nix-shell shell.nix --run "python testing/routes/test_rebuild_logs.py"
"""
import json, os, re, sys, tempfile, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

xdg = Path(tempfile.mkdtemp(prefix="nico-xdg-"))
cache = Path(tempfile.mkdtemp(prefix="nico-cache-"))
cfg = Path(tempfile.mkdtemp(prefix="nico-cfg-"))
os.environ["XDG_CONFIG_HOME"] = str(xdg)
os.environ["XDG_CACHE_HOME"] = str(cache)
(xdg / "nico").mkdir(parents=True)
(xdg / "nico" / "settings.json").write_text(
    json.dumps({"nixos_config_dir": str(cfg), "language": "de", "git_sync": False}), encoding="utf-8")
(cfg / "config.json").write_text(json.dumps({"hosts_dir": "hosts"}), encoding="utf-8")
(cfg / "configuration.nix").write_text("{ ... }: { }\n", encoding="utf-8")

from nico import config_manager, rebuildlog, server  # noqa: E402
from nico.routes import rebuild as rb  # noqa: E402

fails = []
def check(label, cond, got=None):
    print(("  OK   " if cond else "  FAIL ") + label + ("" if cond or got is None else f"  (war: {got})"))
    if not cond: fails.append(label)

LOGS = cache / "nico" / "logs"
check("Archiv unter ~/.cache/nico/logs", rebuildlog.log_dir() == LOGS, rebuildlog.log_dir())

print("1. Name")
t0 = time.mktime((2026, 12, 20, 14, 3, 12, 0, 0, -1))
p = rebuildlog.new_path("switch", "", True, t0)
check("Datum, Modus, Ergebnis", p.name == "2026-12-20_14-03-12_switch_ok.log", p.name)
p = rebuildlog.new_path("boot", "laptop", False, t0)
check("mit Host (Flake)", p.name == "2026-12-20_14-03-12_boot_laptop_failed.log", p.name)
check("Host mit / oder _ fällt weg", rebuildlog.new_path("switch", "../x", True, t0).name.endswith("_switch_ok.log")
      and "_a_b" not in rebuildlog.new_path("switch", "a_b", True, t0).name)
check("Modus geprüft", "_rebuild_" in rebuildlog.new_path("sw/itch", "", True, t0).name)
LOGS.mkdir(parents=True)
first = rebuildlog.new_path("switch", "", True, t0); first.write_text("a")
second = rebuildlog.new_path("switch", "", True, t0)
check("zweiter Lauf in derselben Sekunde: eigene Datei", second != first and second.name.endswith("_ok-2.log"),
      second.name)
second.write_text("b")

print("\n2. Liste und Grenze")
for i in range(12):
    rb._write_rebuild_log(rebuildlog.new_path("test", "", i % 2 == 0, t0 + 60 * (i + 1)), [f"lauf {i}"])
(LOGS / "fremd.txt").write_text("x")
(LOGS / "2026-12-20_15-00-00_switch_ok.log.bak").write_text("x")
logs = rebuildlog.list_logs()
check("fremde Dateien nicht gelistet", all(re.search(r"_(ok|failed|legacy)(-\d+)?\.log$", e["name"]) for e in logs))
check("neueste zuerst", logs[0]["date"] == "2026-12-20 14:15:12", logs[0])
check("Felder", {k for k in logs[0]} == {"name", "date", "mode", "host", "result", "size"}, logs[0])
rebuildlog.prune()
logs = rebuildlog.list_logs()
check("nach dem Aufräumen 10", len(logs) == 10, len(logs))
check("die ältesten sind weg", not first.exists() and not second.exists())
check("fremde Dateien bleiben", (LOGS / "fremd.txt").exists())

print("\n3. Altes nixos-rebuild.log")
legacy = config_manager.REBUILD_LOG_FILE
legacy.write_text("alter Inhalt")
os.utime(legacy, (t0 - 86400, t0 - 86400))
logs = rebuildlog.list_logs()
check("wandert ins Archiv", not legacy.exists() and any(e["result"] == "legacy" for e in logs))
check("als ältester Eintrag", logs[-1]["result"] == "legacy", logs[-1])
check("Inhalt erhalten", (LOGS / logs[-1]["name"]).read_text() == "alter Inhalt")

print("\n4. Routen")
client = server.create_app().test_client()
r = client.get("/api/rebuild/logs").get_json()
check("Liste", len(r["logs"]) == 11 and r["keep"] == 10, (len(r["logs"]), r.get("keep")))
name = r["logs"][3]["name"]
txt = client.get(f"/api/rebuild/log?name={name}").get_data(as_text=True)
check("ein Log per Name", txt == (LOGS / name).read_text(), txt[:60])
check("ohne Namen das neueste", client.get("/api/rebuild/log").get_data(as_text=True)
      == (LOGS / r["logs"][0]["name"]).read_text())
check("../ abgelehnt", client.get("/api/rebuild/log?name=../settings.json").status_code == 404)
check("fremder Name abgelehnt", client.get("/api/rebuild/log?name=fremd.txt").status_code == 404)
target = Path(tempfile.mkdtemp()) / "geheim"; target.write_text("geheim")
link = LOGS / "2026-12-21_10-00-00_switch_ok.log"; link.symlink_to(target)
check("Symlink abgelehnt", client.get(f"/api/rebuild/log?name={link.name}").status_code == 404)
check("Symlink nicht gelistet", link.name not in [e["name"] for e in rebuildlog.list_logs()])

print("\n5. Rebuild schreibt jeden Lauf")
src = Path(rb.__file__).read_text(encoding="utf-8")
check("Rebuild schreibt ins Archiv, ohne Bedingung",
      "rebuildlog.new_path(mode" in src and "if not success or rebuild_log_on" not in src)
check("Rebuild räumt auf", "rebuildlog.prune()" in src)
check("Monitor bekommt den Namen dieses Laufs", "'log_name': log_path.name" in src)
check("Einstellung rebuild_log entfernt", "rebuild_log" not in config_manager.DEFAULT_APP_SETTINGS
      if hasattr(config_manager, "DEFAULT_APP_SETTINGS") else True)
html = (ROOT / "nico" / "templates" / "index.html").read_text(encoding="utf-8")
check("Schalter entfernt, Menüeintrag da", "setting-rebuild-log" not in html and "nixos-logs-btn" in html)

print()
if fails:
    print(f"{len(fails)} FEHLER"); sys.exit(1)
print("Alle Prüfungen bestanden.")
