#!/usr/bin/env python3
"""Zwei Tabs, ein Formular: der zweite überschreibt den ersten nicht still.

Gefunden von Martin am 2026-12-06 in seiner produktiven Config: NiCo in zwei
Tabs. Tab 1 legte den Benutzer „test“ an und speicherte, danach legte Tab 2
„test2“ an und speicherte – nach dem Neuladen von Tab 1 war „test“ weg.
Ursache: outside.changed_outside ließ NiCos letztes Schreiben als „nicht von
außen“ durch, egal aus welchem Tab. Tab 2 hielt das Speichern von Tab 1 für
sein eigenes. Jetzt schickt jeder Tab seine Kennung (X-NiCo-Tab), und die
Ausnahme gilt nur für den Tab, der geschrieben hat.

Geprüft wird:
  1. Martins Ablauf (configuration.nix): Tab B bekommt 409, Tab A's Stand bleibt
  2. Tab A speichert danach normal weiter (eigene Basis erneuert)
  3. derselbe Tab: Nix-Brick-Aktion, dann Formular mit alter Basis – keine Rückfrage
  4. Tab B nach Neuladen: speichert normal
  5. Host-Datei: dasselbe
  6. ohne Kennung (ältere Oberfläche): Verhalten wie bisher

Lauf: nix-shell shell.nix --run "python testing/routes/test_two_tabs.py"
"""
import json, os, re, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

xdg = Path(tempfile.mkdtemp(prefix="nico-xdg-"))
os.environ["XDG_CONFIG_HOME"] = str(xdg)
cfg = Path(tempfile.mkdtemp(prefix="nico-cfg-"))
(cfg / "hosts" / "h1").mkdir(parents=True)
(cfg / "config.json").write_text(json.dumps({"hosts_dir": "hosts"}), encoding="utf-8")
(xdg / "nico").mkdir(parents=True)
(xdg / "nico" / "settings.json").write_text(
    json.dumps({"nixos_config_dir": str(cfg), "language": "de", "git_sync": False}),
    encoding="utf-8")

from nico import config_manager, server  # noqa: E402

fails = []
def check(label, cond, got=None):
    print(("  OK   " if cond else "  FAIL ") + label + ("" if cond or got is None else f"  (war: {got})"))
    if not cond: fails.append(label)

client = server.create_app().test_client()
page = client.get("/").get_data(as_text=True)
csrf = re.search(r'<meta name="csrf-token" content="([^"]+)"', page).group(1)


def hdr(tab):
    h = {"X-CSRF-Token": csrf, "Content-Type": "application/json"}
    if tab:
        h["X-NiCo-Tab"] = tab
    return h


def post(url, body, tab):
    r = client.post(url, headers=hdr(tab), data=json.dumps(body))
    return r.status_code, (r.get_json(silent=True) or {})


def form(rel, tab):
    data = client.get(f"/api/parse/co?path={rel}", headers=hdr(tab)).get_json()
    data.update({"_co_ready": True, "_co_path": rel})
    return data


def read(rel):
    return (cfg / rel).read_text(encoding="utf-8")


CO = "configuration.nix"
HOST = "hosts/h1/default.nix"

s, r = post("/api/config", dict(config_manager.get_defaults(), hostname="start",
                                _co_ready=True, _co_path=CO), "A")
check("Ausgangslage: configuration.nix", s == 200, r)
s, r = post("/api/host/h1/config", {"_co_ready": True, "_co_path": HOST, "hostname": "h1"}, "A")
check("Ausgangslage: Host-Datei", s == 200, r)

print("1. Martins Ablauf")
a = form(CO, "A")
b = form(CO, "B")
a["hostname"] = "vontabA"
s, r = post("/api/config", a, "A")
check("Tab A speichert", s == 200 and r.get("success"), (s, r))
a["_base"] = r.get("_base", a.get("_base"))
b["hostname"] = "vontabB"
s, r = post("/api/config", b, "B")
check("Tab B bekommt 409 ERR_CHANGED_OUTSIDE",
      s == 409 and r.get("error") == "ERR_CHANGED_OUTSIDE", (s, r))
check("Stand von Tab A bleibt", '"vontabA"' in read(CO) and '"vontabB"' not in read(CO))

print("2. Tab A speichert weiter")
a["timezone"] = "Europe/Berlin"
s, r = post("/api/config", a, "A")
check("ohne Rückfrage", s == 200 and r.get("success"), (s, r))
a["_base"] = r.get("_base", a.get("_base"))

print("3. Derselbe Tab: Nix-Brick-Aktion, dann Formular")
s, r = post("/api/brick", {"name": "tabbrick", "section": "SERV", "file": CO}, "A")
check("Brick in Tab A angelegt", s == 200, (s, r))
s, r = post("/api/config", a, "A")        # base from before the brick action
check("Formular in Tab A: keine Rückfrage", s == 200 and r.get("success"), (s, r))
check("Brick bleibt erhalten", "tabbrick" in read(CO))

print("4. Tab B nach Neuladen")
b = form(CO, "B")
b["hostname"] = "vontabB"
s, r = post("/api/config", b, "B")
check("speichert normal", s == 200 and r.get("success"), (s, r))
check("neuer Stand", '"vontabB"' in read(CO))

print("5. Host-Datei")
a = form(HOST, "A")
b = form(HOST, "B")
s, r = post("/api/host/h1/config", dict(a, hostname="h1a"), "A")
check("Tab A speichert Host-Datei", s == 200, (s, r))
s, r = post("/api/host/h1/config", dict(b, hostname="h1b"), "B")
check("Tab B bekommt 409", s == 409 and r.get("file") == HOST, (s, r))
check("Stand von Tab A bleibt", '"h1a"' in read(HOST))

print("6. Ohne Kennung wie bisher")
x = form(CO, None)
y = form(CO, None)
s, r = post("/api/config", dict(x, hostname="ohne1"), None)
check("erstes Speichern", s == 200, (s, r))
s, r = post("/api/config", dict(y, hostname="ohne2"), None)
check("zweites ohne Kennung: keine Rückfrage (altes Verhalten)", s == 200, (s, r))

print()
if fails:
    print("FEHLGESCHLAGEN:", fails)
    sys.exit(1)
print("ALLE PRÜFUNGEN BESTANDEN")
