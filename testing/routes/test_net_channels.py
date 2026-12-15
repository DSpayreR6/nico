#!/usr/bin/env python3
"""Die Channel-Liste aus dem Internet nur mit Freigabe (Martin, 2026-12-15).

Bis dahin lud NiCo die öffentliche nixpkgs-Channel-Liste bei jedem Öffnen des
Flake-Panels ohne Rückfrage (Ausnahme vom 2026-07-03, älter als „Lesen
außerhalb nur mit Freigabe“). Jetzt ist es der fünfte Schalter in
hostread.py (`read_net_channels`), Standard aus. Geprüft:
  1. Ohne Freigabe: kein Netzzugriff (urlopen ist eine Falle), eingebaute
     Liste mit nixos-26.11, source "off".
  2. Einmal erlaubt (Kopfzeile): Netz wird gefragt, nichts gespeichert.
  3. Immer erlaubt (PATCH): Netz wird gefragt.
  4. Eingebaute Liste: unstable + vier stabile, die neueste stabile ist
     nicht älter als der Stand der Optionspfad-Prüfung; die Oberfläche hat
     keine eigene Kopie mehr.

Lauf: nix-shell shell.nix --run "python testing/routes/test_net_channels.py"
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

from nico import config_manager, hostread, server  # noqa: E402

FAILS = []
def check(name, cond, detail=""):
    print(("  OK   " if cond else "  FAIL ") + name + ("" if cond else f"  [{detail}]"))
    if not cond:
        FAILS.append(name)

calls = []
class _Resp:
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def read(self, n=-1):
        return b"<Prefix>nixos-27.05/</Prefix><Prefix>nixos-26.11/</Prefix><Prefix>nixos-unstable/</Prefix>"
def _trap(req, timeout=None):
    calls.append(getattr(req, "full_url", req))
    return _Resp()
server.urllib.request.urlopen = _trap

app = server.create_app()
client = app.test_client()
page = client.get("/").get_data(as_text=True)
m = re.search(r'<meta name="csrf-token" content="([^"]+)"', page)
hdr = {"X-CSRF-Token": m.group(1) if m else "", "Content-Type": "application/json"}

print("1. Ohne Freigabe")
check("Vorgabe aus", config_manager.DEFAULT_APP_SETTINGS.get("read_net_channels") is False)
check("Art in hostread.KINDS", hostread.NET_CHANNELS in hostread.KINDS)
r = client.get("/api/nixos/channels").get_json()
check("kein Netzzugriff", calls == [], calls)
check("source off", r.get("source") == "off", r)
check("eingebaute Liste mit nixos-26.11", "nixos-26.11" in r.get("channels", []), r)

print("2. Einmal erlaubt")
r = client.get("/api/nixos/channels", headers={"X-NiCo-Read-Once": "read_net_channels"}).get_json()
check("Netz gefragt", len(calls) == 1, calls)
check("Liste aus dem Netz", r.get("source") == "remote" and "nixos-27.05" in r["channels"], r)
check("nichts gespeichert", hostread.state()["read_net_channels"] is False)
r = client.get("/api/nixos/channels", headers={"X-NiCo-Read-Once": "read_host_validator"}).get_json()
check("andere Art gibt sie nicht frei", r.get("source") == "off" and len(calls) == 1, r)

print("3. Immer erlaubt")
client.patch("/api/app/settings", headers=hdr, data=json.dumps({"read_net_channels": True}))
check("gespeichert", hostread.state()["read_net_channels"] is True)
r = client.get("/api/nixos/channels").get_json()
check("Netz gefragt", len(calls) == 2 and r.get("source") == "remote", r)

print("4. Eingebaute Liste")
fb = server._FALLBACK_NIXOS_CHANNELS
check("unstable + vier stabile", fb[0] == "nixos-unstable" and len(fb) == 5, fb)
check("absteigend sortiert", fb == server._sort_nixos_channels(set(fb)), fb)
js = (ROOT / "nico/static/js/sidebar.js").read_text(encoding="utf-8")
check("keine Kopie in sidebar.js", "FALLBACK_NIXOS_CHANNELS" not in js
      and not re.search(r"'nixos-\d\d\.\d\d'", js))
html = (ROOT / "nico/templates/index.html").read_text(encoding="utf-8")
check("Schalter in den Einstellungen", 'data-host-read-setting="read_net_channels"' in html)
check("Knopf unter der Auswahl", 'id="flake-channel-net-btn"' in html)

print("\n" + ("ALLE PRÜFUNGEN BESTANDEN" if not FAILS else f"{len(FAILS)} FEHLGESCHLAGEN: {FAILS}"))
sys.exit(1 if FAILS else 0)
