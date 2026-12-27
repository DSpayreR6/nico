#!/usr/bin/env python3
"""Infofenster zu Optionen, Stufe 1 (Martin, 2026-12-18) – Server-Seite.

Die Liste kommt aus `nix eval` auf der Config selbst (optionlist.py); hier
ersetzt ein nachgebildetes subprocess.run den Aufruf, damit der Test ohne
Nix-Store und in Sekunden läuft. Geprüft:
  1. Ohne Freigabe (read_host_options aus): prepare/info antworten
     ERR_HOST_READ_OFF, nix wird nicht aufgerufen.
  2. Die eine Frage: /api/options/answer schaltet Freigabe und „gefragt“.
  3. prepare baut die Liste einmal; info findet exakte Namen und
     `users.users.<name>.…` für `users.users.anna.…`; zweiter prepare ruft
     nix nicht noch einmal auf.
  4. Netz gesperrt: nix läuft mit Proxy auf einen geschlossenen Port, die
     Download-Meldung wird zu ERR_OPT_NOT_LOCAL.
  5. HM-Datei (im HM-Verzeichnis) bekommt die HM-Liste.
  6. Veraltete Liste (Datei geändert): info antwortet sofort mit der alten,
     baut im Hintergrund neu (kein Warten nach jedem Speichern).
  7. Keine Datei: nach dem Bauen liegt im Config-Verzeichnis und im
     XDG-Verzeichnis nichts Neues.
  8. Schalter in den Einstellungen vorhanden; vorgaben: Standard aus.

Lauf: nix-shell shell.nix --run "python testing/routes/test_option_info.py"
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

xdg = Path(tempfile.mkdtemp(prefix="nico-xdg-"))
os.environ["XDG_CONFIG_HOME"] = str(xdg)
cfg = Path(tempfile.mkdtemp(prefix="nico-cfg-"))
(cfg / "configuration.nix").write_text("{ ... }:\n{\n  services.openssh.enable = true;\n}\n")
(cfg / "home").mkdir()
(cfg / "home" / "anna.nix").write_text("{ ... }:\n{\n  home.stateVersion = \"26.05\";\n  programs.git.enable = true;\n}\n")
(xdg / "nico").mkdir(parents=True)
(xdg / "nico" / "settings.json").write_text(
    json.dumps({"nixos_config_dir": str(cfg), "language": "de", "git_sync": False}),
    encoding="utf-8")

from nico import config_manager, hostread, optionlist, server  # noqa: E402

FAILS = []
def check(name, cond, detail=""):
    print(("  OK   " if cond else "  FAIL ") + name + ("" if cond else f"  [{detail}]"))
    if not cond:
        FAILS.append(name)

NIXOS = [
    {"name": "services.openssh.enable", "type": "boolean", "default": {"_type": "literalExpression", "text": "false"},
     "example": None, "description": "Whether to enable the OpenSSH secure shell daemon."},
    {"name": "users.users.<name>.extraGroups", "type": "list of string", "default": [],
     "example": ["wheel"], "description": "The user's auxiliary groups."},
    {"name": "users.users.root.hashedPassword", "type": "null or string", "default": None,
     "example": None, "description": "root only"},
    {"name": "swapDevices.*.device", "type": "string", "default": None, "example": None, "description": "Path."},
]
HM = [{"name": "programs.git.enable", "type": "boolean", "default": False, "example": None,
       "description": "Whether to enable Git."}]

calls = []
mode = {"fail": None}
_real_run = subprocess.run
def fake_run(cmd, *a, **kw):
    if not cmd or cmd[0] != "nix":
        return _real_run(cmd, *a, **kw)
    calls.append((cmd, kw.get("env") or {}))
    expr = cmd[-1]
    if mode["fail"] == "download":
        return subprocess.CompletedProcess(cmd, 1, "", "error: unable to download 'https://github.com/x.tar.gz': Could not connect to server (7)")
    data = HM if "home-manager.users" in expr else NIXOS
    return subprocess.CompletedProcess(cmd, 0, json.dumps(data), "")
optionlist.subprocess.run = fake_run

app = server.create_app()
client = app.test_client()
page = client.get("/").get_data(as_text=True)
m = re.search(r'<meta name="csrf-token" content="([^"]+)"', page)
hdr = {"X-CSRF-Token": m.group(1) if m else "", "Content-Type": "application/json"}

def post(url, body):
    r = client.post(url, headers=hdr, data=json.dumps(body))
    return r.status_code, r.get_json()

print("1. Ohne Freigabe")
st = client.get("/api/options/state").get_json()
check("nicht erlaubt, nicht gefragt", st == {"allowed": False, "asked": False}, st)
code, d = post("/api/options/prepare", {"file": "configuration.nix"})
check("prepare: ERR_HOST_READ_OFF", code == 403 and d.get("error") == hostread.ERR_OFF, (code, d))
code, d = post("/api/options/info", {"path": "services.openssh.enable"})
check("info: ERR_HOST_READ_OFF", code == 403 and d.get("error") == hostread.ERR_OFF, (code, d))
check("nix nicht aufgerufen", calls == [], calls)
check("Standard aus", config_manager.DEFAULT_APP_SETTINGS.get("read_host_options") is False)

print("\n2. Die eine Frage")
code, d = post("/api/options/answer", {"yes": False})
st = client.get("/api/options/state").get_json()
check("Nein: aus, gefragt", st == {"allowed": False, "asked": True}, st)
code, d = post("/api/options/answer", {"yes": True})
st = client.get("/api/options/state").get_json()
check("Ja: an, gefragt", st == {"allowed": True, "asked": True}, st)
check("Ja = Freigabe gespeichert", hostread.state()["read_host_options"] is True)

before_cfg = sorted(p.name for p in cfg.rglob("*"))
before_xdg = sorted(str(p) for p in xdg.rglob("*"))

print("\n3. Liste bauen und nachschlagen")
code, d = post("/api/options/prepare", {"file": "configuration.nix"})
check("prepare ok", code == 200 and d.get("count") == len(NIXOS) and d.get("kind") == "nixos", (code, d))
check("nix einmal aufgerufen", len(calls) == 1, len(calls))
cmd, env = calls[0]
check("--offline", "--offline" in cmd, cmd)
check("kein shell, Pfad nicht im Ausdruck", str(cfg) not in cmd[-1] and env.get("NICO_CFG") == str(cfg))
print("\n4. Netz gesperrt")
check("Proxy auf geschlossenen Port", env.get("https_proxy") == optionlist._NO_NET
      and env.get("http_proxy") == optionlist._NO_NET and "no_proxy" not in env, env.get("https_proxy"))
code, d = post("/api/options/info", {"path": "services.openssh.enable", "file": "configuration.nix"})
o = d.get("option") or {}
check("exakter Name", o.get("name") == "services.openssh.enable" and o.get("default") == "false", d)
code, d = post("/api/options/info", {"path": "users.users.anna.extraGroups", "file": "configuration.nix"})
o = d.get("option") or {}
check("<name> passt auf anna", o.get("name") == "users.users.<name>.extraGroups" and o.get("default") == "[]"
      and o.get("example") == '["wheel"]', d)
code, d = post("/api/options/info", {"path": "users.users.root.hashedPassword"})
check("konkreter Name schlägt Muster", (d.get("option") or {}).get("name") == "users.users.root.hashedPassword", d)
code, d = post("/api/options/info", {"path": "swapDevices.*.device"})
check("Liste von Untermodulen (*)", (d.get("option") or {}).get("name") == "swapDevices.*.device", d)
code, d = post("/api/options/info", {"path": "services.openssh.nope"})
check("unbekannt: null", code == 200 and d.get("option") is None and d.get("stale") is False, d)
code, d = post("/api/options/prepare", {"file": "configuration.nix"})
check("zweites prepare aus dem Speicher", code == 200 and len(calls) == 1, len(calls))

print("\n5. Home-Manager-Datei")
code, d = post("/api/options/info", {"path": "programs.git.enable", "file": "home/anna.nix"})
check("HM-Liste noch nicht da: stale", d.get("stale") is True and d.get("kind") == "hm", d)
code, d = post("/api/options/prepare", {"file": "home/anna.nix"})
check("HM-Liste gebaut", code == 200 and d.get("kind") == "hm" and d.get("count") == 1, (code, d))
code, d = post("/api/options/info", {"path": "programs.git.enable", "file": "home/anna.nix"})
check("HM-Option gefunden", (d.get("option") or {}).get("name") == "programs.git.enable", d)
code, d = post("/api/options/info", {"path": "programs.git.enable", "kind": "hm"})
check("kind hm ausdrücklich (home-manager.users.<n> im Text)", (d.get("option") or {}).get("name") == "programs.git.enable", d)
code, d = post("/api/options/info", {"path": "x", "file": "../../etc/passwd"})
check("Pfad außerhalb: wie NixOS, kein Fehler", code == 200 and d.get("kind") == "nixos", d)

print("\n6. Veraltete Liste")
n = len(calls)
time.sleep(0.01)
(cfg / "configuration.nix").write_text("{ ... }:\n{\n  services.openssh.enable = false;\n}\n")
t0 = time.monotonic()
code, d = post("/api/options/info", {"path": "services.openssh.enable", "file": "configuration.nix"})
check("antwortet sofort mit der alten Liste", d.get("stale") is False and (d.get("option") or {}).get("name"), d)
for _ in range(100):
    if len(calls) > n and optionlist.cached(str(cfg), "", "nixos") is not None:
        break
    time.sleep(0.05)
check("im Hintergrund neu gebaut", len(calls) == n + 1 and optionlist.cached(str(cfg), "", "nixos") is not None,
      (len(calls), n))

print("\n7. Keine Datei")
after_cfg = sorted(p.name for p in cfg.rglob("*"))
after_xdg = sorted(str(p) for p in xdg.rglob("*"))
check("Config-Verzeichnis unverändert (bis auf die geänderte Datei)", after_cfg == before_cfg, set(after_cfg) ^ set(before_cfg))
check("XDG unverändert", after_xdg == before_xdg, set(after_xdg) ^ set(before_xdg))

print("\n4b. Download versucht → ERR_OPT_NOT_LOCAL")
optionlist.clear()
mode["fail"] = "download"
code, d = post("/api/options/prepare", {"file": "configuration.nix"})
check("ERR_OPT_NOT_LOCAL", code == 502 and d.get("error") == optionlist.ERR_NOT_LOCAL, (code, d))
mode["fail"] = None

print("\n8. Oberfläche")
check("Schalter in den Einstellungen", 'data-setting="read_host_options"' in page)
check("optioninfo.js geladen", "/static/js/optioninfo.js" in page)

print("\n9. Pfad zerlegen")
check("Anführungszeichen", optionlist.split_path('fileSystems."/".fsType') == ("fileSystems", "/", "fsType"))

print("\n10. Vorschläge (Stufe 2): OptionList.children")
L = optionlist.OptionList([
    {"name": "services.pipewire.enable", "type": "boolean", "default": False},
    {"name": "services.pipewire.alsa.enable", "type": "boolean", "default": False},
    {"name": "services.pipewire.alsa.support32Bit", "type": "boolean", "default": False},
    {"name": "services.pipewire.pulse.enable", "type": "boolean", "default": False},
    {"name": "services.printing.enable", "type": "boolean", "default": False},
    {"name": "services.openssh.enable", "type": "boolean", "default": False},
    {"name": "services.cupsprint.enable", "type": "boolean", "default": False},
    {"name": "time.timeZone", "type": "null or string", "default": None,
     "example": {"_type": "literalExpression", "text": '"America/New_York"'}},
    {"name": "networking.hostName", "type": "string", "default": "nixos"},
    {"name": "boot.kernelModules", "type": "list of string", "default": [],
     "example": {"_type": "literalExpression", "text": '[\n  "kvm-intel"\n]'}},
    {"name": "nix.settings", "type": "attribute set", "default": {}},
    {"name": "nix.settings.substituters", "type": "list of string", "default": []},
    {"name": "users.users.<name>.extraGroups", "type": "list of string", "default": []},
    {"name": "users.users.<name>.isNormalUser", "type": "boolean", "default": False},
    {"name": "users.users.root.hashedPassword", "type": "null or string", "default": None},
    {"name": "swapDevices.*.device", "type": "string", "default": None},
])
names = lambda items: [i["name"] for i in items]
r = L.children("services.pipewire")
check("unter services.pipewire: alsa, enable, pulse", names(r) == ["alsa", "enable", "pulse"], names(r))
check("alsa ist Gruppe, enable Option", r[0]["group"] and not r[1]["group"] and r[1]["type"] == "boolean", r)
check("Ja/Nein-Option: Wert true", r[1]["value"] == "true", r[1])
r = L.children("services", "p")
check("services + p: nur Wortanfang (pipewire, printing), nicht openssh", names(r) == ["pipewire", "printing"], names(r))
r = L.children("services", "sh")
check("zwei Zeichen: Wortmitte zählt noch nicht", names(r) == [], names(r))
r = L.children("services", "SSH")
check("ab drei Zeichen ohne Treffer am Anfang: Wortmitte, Groß/klein egal", names(r) == ["openssh"], names(r))
r = L.children("services", "pri")
check("Treffer am Anfang verdrängt Wortmitte (nicht cupsprint)", names(r) == ["printing"], names(r))
r = L.children("services", "rint")
check("ohne Treffer am Anfang: alle mit rint", names(r) == ["cupsprint", "printing"], names(r))
r = L.children("", "ti")
check("oberste Ebene: time", names(r) == ["time"] and r[0]["group"], r)
r = L.children("time", "")
check("Wert: das Beispiel", r[0]["value"] == '"America/New_York"', r)
r = L.children("networking")
check("Wert: sonst die Vorgabe", r[0]["value"] == '"nixos"' or r[0]["value"] == "nixos", r)
r = L.children("boot")
check("Wert: mehrzeiliges Beispiel nicht, Vorgabe []", r[0]["value"] == "[]", r)
r = L.children("nix")
check("Option und Gruppe zugleich", r == [{"name": "settings", "group": True, "type": "attribute set",
                                          "value": "{ }"}] or (r[0]["group"] and r[0]["type"] == "attribute set"), r)
r = L.children("users.users.anna")
check("Platzhalter <name> passt auf anna", names(r) == ["extraGroups", "isNormalUser"], names(r))
r = L.children("users.users")
check("Platzhalter selbst wird nicht vorgeschlagen, root schon", names(r) == ["root"], names(r))
r = L.children('users.users."anna"', "is")
check("Name in Anführungszeichen", names(r) == ["isNormalUser"], names(r))
r = L.children("swapDevices.*")
check("Liste: swapDevices.* → device", names(r) == ["device"], names(r))
check("Höchstzahl", len(optionlist.OptionList(
    [{"name": f"a.o{i:03}", "type": "string"} for i in range(80)]).children("a")) == optionlist.LIMIT)

print("\n10b. Über einer Gruppe (OptionList.group)")
g = L.group("services.pipewire")
check("Gruppe: Anzahl aller Optionen darunter", g and g["count"] == 4, g)
check("… direkte Unterpunkte, Gruppe markiert",
      g and [(c["name"], c["group"]) for c in g["children"]] == [("alsa", True), ("enable", False), ("pulse", True)], g)
check("… Typ der Option dabei", g and g["children"][1]["type"] == "boolean", g)
check("… nichts weiter", g and g["more"] == 0, g)
check("eine Option ist keine Gruppe", L.group("services.pipewire.alsa.support32Bit") is None)
check("Unbekanntes: nichts", L.group("services.nope") is None and L.group("") is None)
big = optionlist.OptionList([{"name": f"a.o{i:03}.x", "type": "string"} for i in range(20)])
g = big.group("a")
check("höchstens 15 Unterpunkte, Rest gezählt", len(g["children"]) == 15 and g["more"] == 5 and g["count"] == 20, g)
check("Muster zählt mit (users.users.anna)", optionlist.OptionList(NIXOS).group("users.users.anna")["count"] == 1)

print("\n11. Route /api/options/complete")
post("/api/options/prepare", {"file": "configuration.nix"})
code, d = post("/api/options/complete", {"file": "configuration.nix", "prefix": "services.openssh", "partial": "en"})
check("liefert enable", code == 200 and [i["name"] for i in d.get("items", [])] == ["enable"], (code, d))
code, d = post("/api/options/info", {"file": "configuration.nix", "path": "services.openssh"})
check("Route: Gruppe statt Option", code == 200 and d.get("option") is None
      and (d.get("group") or {}).get("count") == 1, (code, d))
code, d = post("/api/options/info", {"file": "configuration.nix", "path": "services.openssh.enable"})
check("Route: Option ohne Gruppe", d.get("option") and d.get("group") is None, d)
js = (ROOT / "nico" / "static" / "js" / "optioninfo.js").read_text(encoding="utf-8")
check("Fenster kennt die Gruppe", "groupHtml(hit.group)" in js and "optInfo.groupMore" in js)

print()
if FAILS:
    print(f"{len(FAILS)} FEHLER")
    sys.exit(1)
print("Alle Prüfungen bestanden.")
