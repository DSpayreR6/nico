"""Test: /api/parse/co gibt ein vollständiges Formular – unverändert
zurückgeschickt ergibt es dieselbe Datei.

Hintergrund (2026-12-26, Probe für NiCo Terminal): parse/co lieferte nur die
Felder, die in der Datei stehen. Das Web-Formular leert sich vorher und
schickt jedes Feld mit, darum fiel nichts auf. Wer die Antwort direkt
zurückschickte, bekam für jedes fehlende Feld den Standardwert des
Generators: in 5 von 11 Test-Configs stand danach
`networking.networkmanager.enable = true;` in der Datei. parse/co füllt
fehlende Felder jetzt mit config_manager.EMPTY_FORM auf.

Geprüft mit allen von NiCo geschriebenen Test-Configs
(testing/configs/*/result mit configuration.nix):
  1. jede Antwort enthält jedes Feld des leeren Formulars
  2. zurückgeschickt: Erfolg, keine .nix-Datei ändert sich (Byte für Byte)
  3. dasselbe für jede Host-Datei (hosts/<name>/default.nix über
     /api/host/<name>/config, der Host-Modus des Webs; 8 Dateien,
     NiCo Terminal Schritt 5)

Die Profile von make_test_config.py fehlen absichtlich: zwei davon haben eine
Hardware-Datei ohne Einbindung, die NiCo beim Schreiben ergänzt – im Web
genauso, das ist gewolltes Verhalten und kein Rundweg-Fehler.

Läuft ohne Server und ohne Browser (Flask-Testclient).
"""
import json, os, pathlib, re, shutil, sys, tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

tmp = pathlib.Path(tempfile.mkdtemp(prefix="nico-roundtrip-"))
for k in ("XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_RUNTIME_DIR"):
    (tmp / k).mkdir()
    os.environ[k] = str(tmp / k)
(tmp / "XDG_CONFIG_HOME" / "nico").mkdir()

from nico import config_manager  # noqa: E402
from nico.brix import PKG_INACTIVE_KNOWN  # noqa: E402
SETTINGS = tmp / "XDG_CONFIG_HOME" / "nico" / "settings.json"
config_manager.APP_SETTINGS_FILE = SETTINGS
from nico.server import create_app  # noqa: E402

fails = []
def check(label, cond, got=None):
    print(("  OK   " if cond else "  FAIL ") + label + ("" if cond or got is None else f"  (war: {got})"))
    if not cond:
        fails.append(label)


configs = sorted(r for r in (ROOT / "testing/configs").glob("*/result")
                 if (r / "configuration.nix").exists())
check("Test-Configs gefunden", len(configs) >= 5, len(configs))

for src in configs:
    name = src.parent.name
    print(f"\n{name}")
    cfg = tmp / name
    shutil.copytree(src, cfg)
    SETTINGS.write_text(json.dumps({
        "nixos_config_dir": str(cfg), "own_config": str(cfg), "configs": [str(cfg)],
        "language": "de", "options_asked": True, "git_sync": False}), encoding="utf-8")
    app = create_app()
    c = app.test_client()
    tok = re.search(r'name="csrf-token" content="([^"]+)"', c.get("/").get_data(as_text=True)).group(1)
    h = {"X-CSRF-Token": tok}
    files = [p for p in cfg.rglob("*.nix") if ".git" not in p.parts]
    before = {p: p.read_bytes() for p in files}

    r = c.get("/api/parse/co?path=configuration.nix", headers=h)
    data = r.get_json() or {}
    check("parse/co antwortet", r.status_code == 200 and not data.get("error"),
          (r.status_code, data.get("error")))
    missing = sorted(set(config_manager.EMPTY_FORM) - set(data))
    check("jedes Feld des leeren Formulars dabei", not missing, missing[:5])
    check("Paketliste als vollständig markiert", data.get(PKG_INACTIVE_KNOWN) is True)

    body = {**data, "_co_ready": True, "_co_path": "configuration.nix"}
    r = c.post("/api/config", json=body, headers=h)
    res = r.get_json() or {}
    check("unverändert zurückgeschickt: gespeichert", r.status_code == 200 and res.get("success"),
          (r.status_code, res.get("error")))
    now = [p for p in cfg.rglob("*.nix") if ".git" not in p.parts]
    changed = sorted(str(p.relative_to(cfg)) for p in now if before.get(p) != p.read_bytes())
    check("keine .nix-Datei geändert", not changed, changed)

    hosts_dir = config_manager.load_config_settings(str(cfg)).get("hosts_dir", "hosts")
    for f in sorted((cfg / hosts_dir).glob("*/default.nix")) if (cfg / hosts_dir).is_dir() else []:
        rel, host = str(f.relative_to(cfg)), f.parent.name
        before = {p: p.read_bytes() for p in cfg.rglob("*.nix") if ".git" not in p.parts}
        d = c.get(f"/api/parse/co?path={rel}", headers=h).get_json() or {}
        r = c.post(f"/api/host/{host}/config", headers=h,
                   json={**d, "_co_ready": True, "_co_path": rel})
        res = r.get_json() or {}
        changed = sorted(str(p.relative_to(cfg)) for p in cfg.rglob("*.nix")
                         if ".git" not in p.parts and before.get(p) != p.read_bytes())
        check(f"{rel}: zurückgeschickt, nichts geändert",
              r.status_code == 200 and res.get("success") and not changed,
              (r.status_code, res.get("error"), changed))

print("\n" + ("ALLE PRÜFUNGEN BESTANDEN" if not fails else f"FEHLGESCHLAGEN: {len(fails)}"))
sys.exit(1 if fails else 0)
