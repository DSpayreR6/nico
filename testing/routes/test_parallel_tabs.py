#!/usr/bin/env python3
"""Zwei Tabs gleichzeitig (Revision 2026-12-19, Befund 04).

  1. Formular: zwei Speichern mit derselben Basis zur selben Zeit – nur eines
     schreibt, das andere bekommt ERR_CHANGED_OUTSIDE (vorher: beide 200).
  2. Flake-Formular: schickt jetzt seine Basis mit; eine Änderung von außen
     wird nicht mehr still überschrieben, „Überschreiben“ geht weiter.
  3. Einstellungen: zwei gleichzeitige Änderungen verschiedener Schlüssel –
     beide bleiben erhalten (Lesen, Zusammenführen, Schreiben unter Sperre).

Lauf: nix-shell shell.nix --run "python testing/routes/test_parallel_tabs.py"
"""
import json
import os
import re
import sys
import tempfile
import threading
import time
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
(cfg / "config.json").write_text(json.dumps({"hosts_dir": "hosts", "hm_dir": "home"}), encoding="utf-8")

from nico import config_manager, generator, server  # noqa: E402

FAILS = []
def check(name, cond, detail=""):
    print(("  OK   " if cond else "  FAIL ") + name + ("" if cond else f"  [{detail}]"))
    if not cond:
        FAILS.append(name)

data = {"hostname": "vm", "username": "nico"}
config_manager.save_config(str(cfg), data)

app = server.create_app()
c0 = app.test_client()
page = c0.get("/").get_data(as_text=True)
m = re.search(r'<meta name="csrf-token" content="([^"]+)"', page)
TOKEN = m.group(1) if m else ""

def tab(name):
    c = app.test_client()
    return c, {"X-CSRF-Token": TOKEN, "X-NiCo-Tab": name, "Content-Type": "application/json"}

print("1. Formular: zwei Tabs speichern gleichzeitig")
ca, ha = tab("A")
cb, hb = tab("B")
base_a = ca.get("/api/parse/co?path=configuration.nix", headers=ha).get_json().get("_base")
base_b = cb.get("/api/parse/co?path=configuration.nix", headers=hb).get_json().get("_base")
check("beide Tabs haben eine Basis", bool(base_a) and bool(base_b))

real_save = config_manager.save_config
def slow_save(d, x):
    time.sleep(0.4)          # widen the window between comparison and write
    return real_save(d, x)
config_manager.save_config = slow_save
results = {}
def post(name, client, hdr, base, tz):
    body = {**data, "timezone": tz, "_co_ready": True, "_co_path": "configuration.nix", "_base": base}
    results[name] = client.post("/api/config", headers=hdr, data=json.dumps(body))
try:
    ta = threading.Thread(target=post, args=("A", ca, ha, base_a, "Europe/Berlin"))
    tb = threading.Thread(target=post, args=("B", cb, hb, base_b, "Europe/Paris"))
    ta.start(); time.sleep(0.05); tb.start()
    ta.join(5); tb.join(5)
finally:
    config_manager.save_config = real_save
codes = sorted(r.status_code for r in results.values())
check("eines schreibt, eines wird gefragt (200 + 409)", codes == [200, 409],
      {k: (r.status_code, r.get_json()) for k, r in results.items()})
loser = next((r for r in results.values() if r.status_code == 409), None)
check("… mit ERR_CHANGED_OUTSIDE",
      loser is not None and (loser.get_json() or {}).get("error") == "ERR_CHANGED_OUTSIDE")
check("auf der Platte steht Tab A", "Europe/Berlin" in (cfg / "configuration.nix").read_text())

print("\n2. Flake-Formular mit Basis")
r = ca.post("/api/flake/create", headers=ha, data=json.dumps({}))
check("Flake angelegt", (r.get_json() or {}).get("success") is True, r.get_json())
fl = ca.get("/api/file?path=flake.nix", headers=ha).get_json()
fbase = fl.get("_base")
check("Basis für flake.nix", bool(fbase))
kate = (cfg / "flake.nix").read_text().replace('description = "', 'description = "Kate: ', 1)
(cfg / "flake.nix").write_text(kate, encoding="utf-8")
r = ca.post("/api/config/flake", headers=ha, data=json.dumps(
    {"flake_description": "aus dem Formular", "_base": fbase}))
check("Änderung von außen erkannt (409 ERR_CHANGED_OUTSIDE)",
      r.status_code == 409 and (r.get_json() or {}).get("error") == "ERR_CHANGED_OUTSIDE",
      (r.status_code, r.get_json()))
check("flake.nix unverändert", (cfg / "flake.nix").read_text() == kate)
r = ca.post("/api/config/flake", headers=ha, data=json.dumps(
    {"flake_description": "aus dem Formular", "_base": fbase, "_overwrite": True}))
body = r.get_json() or {}
check("Überschreiben geht", body.get("success") is True, body)
check("neue Basis zurück", bool(body.get("_base")) and body.get("_base") != fbase)
check("Formularwert geschrieben", "aus dem Formular" in (cfg / "flake.nix").read_text())
r = ca.post("/api/config/flake", headers=ha, data=json.dumps(
    {"flake_description": "zweites Speichern", "_base": body.get("_base")}))
check("nächstes Speichern mit neuer Basis ohne Rückfrage", (r.get_json() or {}).get("success") is True,
      r.get_json())

print("\n3. Einstellungen gleichzeitig ändern")
real_get = config_manager.get_app_settings
def slow_get():
    s = real_get()
    time.sleep(0.3)
    return s
config_manager.get_app_settings = slow_get
try:
    t1 = threading.Thread(target=config_manager.save_app_settings, args=({"theme": "dunkel"},))
    t2 = threading.Thread(target=config_manager.save_app_settings, args=({"read_host_validator": False},))
    t1.start(); time.sleep(0.05); t2.start(); t1.join(5); t2.join(5)
finally:
    config_manager.get_app_settings = real_get
s = config_manager.get_app_settings()
check("beide Schlüssel erhalten", s.get("theme") == "dunkel" and s.get("read_host_validator") is False, s)

print()
if FAILS:
    print(f"{len(FAILS)} FEHLER")
    sys.exit(1)
print("Alle Prüfungen bestanden.")
