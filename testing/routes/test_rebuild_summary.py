#!/usr/bin/env python3
"""Zusammenfassung nach dem Rebuild (Martin, 2026-12-06).

Nach einem erfolgreichen Rebuild zeigt ein eigenes Fenster: heruntergeladen,
auf diesem Rechner gebaut, deine Programme von Version a auf b, Kernel und
NixOS, der Rest eingeklappt. „Deine Programme“ sind die Paketlisten und die
eingeschalteten programs./services.-Module – Firefox steht in Martins Config
als programs.firefox, nicht in der Paketliste.

Geprüft wird:
  1. Zerlegen der Ausgabe von nix store diff-closures (Farben, ∅, mehrere
     Versionen, Zeilen nur mit Größe)
  2. Namen der gebauten Pakete aus .drv-Pfaden
  3. eigene Programme: Paketlisten (auch with pkgs; und kdePackages.kate),
     programs.*/services.* mit enable = true, Nix-Brick ja, deaktivierter
     Brick nein, Flatpak erkannt
  4. Aufteilung: deine Programme, Kernel/NixOS, der Rest
  5. Route /api/rebuild/summary: ohne Lauf, falsche Job-Kennung, ohne
     Freigabe (nur Zahlen), mit Freigabe (Versionen)
  6. Einstellung rebuild_summary: Vorgabe an, nur bool
  7. Texte in allen sieben Sprachen

Lauf: nix-shell shell.nix --run "python testing/routes/test_rebuild_summary.py"
"""
import json, os, re, sys, tempfile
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

from nico import config_manager, prebuild, rebuildsummary as rs, server  # noqa: E402
from nico.routes import rebuild as rb  # noqa: E402

fails = []
def check(label, cond, got=None):
    print(("  OK   " if cond else "  FAIL ") + label + ("" if cond or got is None else f"  (war: {got})"))
    if not cond: fails.append(label)

print("1. diff-closures zerlegen")
SAMPLE = ("\x1b[1mfirefox\x1b[0m: 142.0 → 143.0, \x1b[31;1m+5.2 MiB\x1b[0m\n"
          "linux: 6.12.4 → 6.12.6, +1.0 MiB\n"
          "kate: ∅ → 25.08.1, +12.3 MiB\n"
          "teamviewer: 15.70 → ∅, -80 MiB\n"
          "python3.13-foo: 1.2, 1.3 → 1.4\n"
          "glibc: +12.3 KiB\n"
          "nixos-system-nix-desktop: 26.05.20261201.c555305 → 26.05.20261205.abcdef0\n")
e = rs.parse_diff_closures(SAMPLE)
names = [x["name"] for x in e]
check("Zeile nur mit Größe ausgelassen", "glibc" not in names, names)
check("sechs Einträge", len(e) == 6, names)
ff = next((x for x in e if x["name"] == "firefox"), {})
check("Farben weg, Versionen und Größe", ff == {"name": "firefox", "before": "142.0", "after": "143.0",
                                                 "size": "+5.2 MiB"}, ff)
check("neu: before leer", next(x for x in e if x["name"] == "kate")["before"] == "")
check("entfernt: after leer", next(x for x in e if x["name"] == "teamviewer")["after"] == "")
check("mehrere Versionen bleiben stehen",
      next(x for x in e if x["name"] == "python3.13-foo")["before"] == "1.2, 1.3")

print("2. gebaute Pakete")
check("Name aus .drv", rs.built_name("/nix/store/" + "a" * 32 + "-solidcraft-0.56.0.drv") == "solidcraft-0.56.0")
check("kein .drv: leer", rs.built_name("/nix/store/xyz") == "")

print("3. eigene Programme")
(cfg / "configuration.nix").write_text("""{ config, pkgs, ... }: {
  environment.systemPackages = with pkgs; [
    git
    kdePackages.kate   # Editor
    "${pkgs.hello}"
  ];
  programs.firefox = {
    enable = true;
    languagePacks = [ "de" ];
  };
  services.syncthing.enable = true;
  services.openssh.enable = false;
  services.flatpak.enable = true;
# <brick: PROG / #1 obs>
  programs.obs-studio.enable = true;
# </brick: obs>
# <brick: PROG / #2 alt inactive>
#   programs.steam.enable = true;
# </brick: alt>
}
""", encoding="utf-8")
(cfg / "home").mkdir(exist_ok=True)
(cfg / "home" / "martin.nix").write_text("{ pkgs, ... }: { home.packages = [ pkgs.gimp ]; }\n",
                                         encoding="utf-8")
own, flatpak = rs.own_names(str(cfg))
for want in ("git", "kate", "firefox", "syncthing", "obs-studio", "gimp", "flatpak"):
    check(f"enthält {want}", want in own, sorted(own))
for not_want in ("openssh", "steam", "pkgs", "with", "languagePacks", "hello", "de"):
    check(f"nicht {not_want}", not_want not in own, sorted(own))
check("Flatpak erkannt", flatpak is True)

print("4. Aufteilung")
g = rs.split(e, own)
check("deine Programme", [x["name"] for x in g["mine"]] == ["firefox", "kate"], g["mine"])
check("Kernel und NixOS", [x["name"] for x in g["system"]] == ["linux", "nixos-system-nix-desktop"], g["system"])
check("der Rest", sorted(x["name"] for x in g["rest"]) == ["python3.13-foo", "teamviewer"], g["rest"])

print("5. Route")
c = server.create_app().test_client()
rb._summary.clear()
check("ohne Lauf: nicht verfügbar", c.get("/api/rebuild/summary").get_json() == {"available": False})
prebuild_heavy = prebuild.heavy_builds
prebuild.heavy_builds = lambda drvs, stop=None: [{"name": "solidcraft"}]
rb._summary.update({"job_id": "j1", "mode": "switch", "hostname": "x", "nixos_dir": str(cfg),
                    "downloaded": 123456789, "drvs": ["/nix/store/x-solidcraft.drv"],
                    "allowed": False, "old": "", "new": ""})
d = c.get("/api/rebuild/summary?job=anders").get_json()
check("andere Job-Kennung: nicht verfügbar", d == {"available": False}, d)
d = c.get("/api/rebuild/summary?job=j1").get_json()
check("ohne Freigabe: Zahlen, keine Versionen",
      d.get("available") and d.get("downloaded") == 123456789 and d.get("built") == ["solidcraft"]
      and d.get("versions") is None and d.get("allowed") is False, d)
rb._summary.clear()
diff_orig = rs.diff_closures
rs.diff_closures = lambda old, new: e if (old, new) == ("/nix/store/alt", "/nix/store/neu") else None
rb._summary.update({"job_id": "j2", "mode": "boot", "hostname": "x", "nixos_dir": str(cfg),
                    "downloaded": 0, "drvs": [], "allowed": True,
                    "old": "/nix/store/alt", "new": "/nix/store/neu"})
d = c.get("/api/rebuild/summary").get_json()
v = d.get("versions") or {}
check("mit Freigabe: Versionen aufgeteilt",
      [x["name"] for x in v.get("mine", [])] == ["firefox", "kate"] and len(v.get("rest", [])) == 2, v)
check("boot wird mitgegeben, Flatpak-Hinweis", d.get("mode") == "boot" and d.get("flatpak") is True, d)
print("5b. Freigabe erst im Fenster: vorige Generation nachträglich")
import time as _time
prof = Path(tempfile.mkdtemp(prefix="nico-prof-"))
store = Path(tempfile.mkdtemp(prefix="nico-store-"))
for n in (5, 6, 7):
    (store / f"sys{n}").mkdir()
    (prof / f"system-{n}-link").symlink_to(store / f"sys{n}")
old_t = _time.time() - 3600
for n in (5, 6):
    os.utime(prof / f"system-{n}-link", (old_t, old_t), follow_symlinks=False)
new7 = os.path.realpath(store / "sys7")
check("neue Generation: die davor",
      rs.previous_system(new7, _time.time() - 60, prof) == os.path.realpath(store / "sys6"))
check("keine neue Generation (älter als der Start): kein Vergleich",
      rs.previous_system(os.path.realpath(store / "sys6"), _time.time() - 60, prof)
      == os.path.realpath(store / "sys6"))
check("kein Systemstand (test): leer", rs.previous_system("/nix/store/irgendwas", 0, prof) == "")
rb._summary.clear()
after_orig, prev_orig = rs.system_after, rs.previous_system
rs.system_after = lambda mode: "/nix/store/neu"
rs.previous_system = lambda new, since, profiles=None: "/nix/store/alt"
rb._summary.update({"job_id": "j3", "mode": "switch", "hostname": "x", "nixos_dir": str(cfg),
                    "started": 0, "duration": 754, "downloaded": 0, "drvs": [], "allowed": False,
                    "old": "", "new": ""})
d = c.get("/api/rebuild/summary").get_json()
check("ohne Freigabe: noch keine Versionen", d.get("versions") is None and d.get("allowed") is False, d)
check("Dauer in Sekunden", d.get("duration") == 754, d.get("duration"))
config_manager.save_app_settings({"read_host_generations": True})
d = c.get("/api/rebuild/summary").get_json()
check("nach der Freigabe: Versionen ohne neuen Rebuild",
      d.get("allowed") is True and [x["name"] for x in (d.get("versions") or {}).get("mine", [])] == ["firefox", "kate"], d)
rb._summary.update({"mode": "test", "allowed": False, "old": "", "new": ""})
rb._summary.pop("entries", None)
d = c.get("/api/rebuild/summary").get_json()
check("Modus test: nachträglich nicht", d.get("versions") is None, d)
config_manager.save_app_settings({"read_host_generations": False})
rs.system_after, rs.previous_system = after_orig, prev_orig
rs.diff_closures = diff_orig
prebuild.heavy_builds = prebuild_heavy

print("6. Einstellung")
check("Vorgabe an", config_manager.get_app_settings().get("rebuild_summary") is True)
page = c.get("/").get_data(as_text=True)
csrf = re.search(r'<meta name="csrf-token" content="([^"]+)"', page).group(1)
H = {"X-CSRF-Token": csrf}
c.patch("/api/app/settings", headers=H, json={"rebuild_summary": "nein"})
check("kein bool: nicht gespeichert", config_manager.get_app_settings().get("rebuild_summary") is True)
c.patch("/api/app/settings", headers=H, json={"rebuild_summary": False})
check("aus gespeichert", config_manager.get_app_settings().get("rebuild_summary") is False)

print("7. Texte")
KEYS = ["rebuild.optSummary", "summary.title", "summary.boot", "summary.downloaded", "summary.built",
        "summary.builtNone", "summary.mine", "summary.system", "summary.rest", "summary.colName", "summary.colBefore",
        "summary.colAfter", "summary.noVersionChange", "summary.needsRelease", "summary.flatpak",
        "summary.dontShow", "admin.settings.rebuildSummary", "admin.settings.rebuildSummaryHint",
        "summary.duration", "summary.durS", "summary.durMS", "summary.durHM", "summary.needsReleaseNow"]
for p in sorted((ROOT / "nico" / "static" / "lang").glob("*.json")):
    data = json.loads(p.read_text(encoding="utf-8"))
    missing = [k for k in KEYS if not data.get(k)]
    check(f"{p.stem}: alle Schlüssel", not missing, missing)

print()
if fails:
    print("FEHLGESCHLAGEN:", fails)
    sys.exit(1)
print("ALLE PRÜFUNGEN BESTANDEN")
