#!/usr/bin/env python3
"""Profi-Modus, 2026-12-15 (manifest 0.28.0).

Martin: NiCo ganz ohne Panel, der Editor bekommt die volle Breite. Drei
Stufen statt zwei – Panel / Textmodus / Profi – in der Importfrage und in den
Einstellungen, gespeichert als `panel_default` in config.json ("p", "r",
neu "x"). Im Profi-Modus ist jede Datei Text, auch eine mit `#p`; die
Markierungen bleiben unangetastet.

Geprüft wird:
  1. core: pro_mode, panel_default, effective_panel_mode, file_in_raw_mode –
     eine #p-Datei gilt im Profi-Modus als Text, im Textmodus weiter als
     Panel; eine Datei außerhalb der Config bleibt unberührt.
  2. Import mit edit_mode=x: alle Dateien Byte für Byte, panel_default=x,
     die Antwort nennt x.
  3. Danach ändert nichts: GET /api/config, GET /api/file (panel_mode r),
     Panel-Speichern (POST /api/config) lässt die #p-Datei stehen.
  4. Speichern im Textmodus ist erlaubt, auch für eine #p-configuration.nix;
     die #p-Markierung bleibt dabei stehen.
  5. Aufs Panel umschalten wird abgewiesen (ERR_PRO_MODE), aufs Textmodus
     nicht.
  6. PATCH /api/config/settings nimmt p, r, x an, anderes nicht.
  7. Oberfläche: Importfrage mit drei Stufen und Textmodus vorgewählt,
     Auswahl in den Einstellungen, CSS blendet linke Spalte und Schalter aus.

Lauf: nix-shell shell.nix --run "python testing/routes/test_pro_mode.py"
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

from nico import config_manager, core, generator, server  # noqa: E402

fails = []


def check(label, cond, got=None):
    print(("  OK   " if cond else "  FAIL ") + label
          + ("" if cond or got is None else f"  (war: {got})"))
    if not cond:
        fails.append(label)


def set_default(value):
    config_manager.save_config_settings(cfg, {**config_manager.load_config_settings(cfg),
                                              "panel_default": value})


PANEL = generator.generate_configuration_nix(
    {**config_manager.get_defaults(), "hostname": "profi-pc"})
SOURCE = {
    "configuration.nix": PANEL,
    "hardware-configuration.nix": (
        "{ config, lib, ... }:\n{\n  boot.initrd.availableKernelModules = [ \"ahci\" ];\n}\n"),
    "modules/desktop.nix": "{ pkgs, ... }:\n{\n  services.xserver.enable = true; # X\n}\n",
}


def write_source() -> Path:
    src = Path(tempfile.mkdtemp(prefix="nico-src-"))
    for rel, text in SOURCE.items():
        (src / rel).parent.mkdir(parents=True, exist_ok=True)
        (src / rel).write_text(text, encoding="utf-8")
    return src


def unchanged(label):
    diffs = [rel for rel, text in SOURCE.items()
             if (cfg / rel).read_text(encoding="utf-8") != text]
    check(label, not diffs, diffs)


# ── 1. core ──────────────────────────────────────────────────────────────────
print("1. core")
check("PANEL_DEFAULTS = p, r, x", core.PANEL_DEFAULTS == ("p", "r", "x"))
check("Panel-Datei trägt #p", core.get_panel_mode(PANEL) == "p")
(cfg / "a.nix").write_text("{ }\n", encoding="utf-8")
(cfg / "b.nix").write_text(PANEL, encoding="utf-8")
outside_dir = Path(tempfile.mkdtemp(prefix="nico-out-"))
(outside_dir / "b.nix").write_text(PANEL, encoding="utf-8")
EXPECT = {
    # default: (pro, panel_default, a raw, b raw, effective of #p, outside raw)
    "p": (False, "p", False, False, "p", False),
    "r": (False, "r", True, False, "p", False),
    "x": (True, "r", True, True, "r", False),
}
for value, (pro, default, a_raw, b_raw, eff, out_raw) in EXPECT.items():
    set_default(value)
    got = (core.pro_mode(str(cfg)), core.panel_default(str(cfg)),
           core.file_in_raw_mode(cfg / "a.nix"), core.file_in_raw_mode(cfg / "b.nix"),
           core.effective_panel_mode(str(cfg), PANEL),
           core.file_in_raw_mode(outside_dir / "b.nix"))
    check(f"panel_default={value}", got == (pro, default, a_raw, b_raw, eff, out_raw), got)
(cfg / "a.nix").unlink()
(cfg / "b.nix").unlink()
set_default("p")

# ── 2. Import als Profi ──────────────────────────────────────────────────────
app = server.create_app()
client = app.test_client()
page = client.get("/").get_data(as_text=True)
m = re.search(r'<meta name="csrf-token" content="([^"]+)"', page)
token = m.group(1) if m else ""
hdr = {"X-CSRF-Token": token, "Content-Type": "application/json"}

print("2. Import als Profi")
src = write_source()
r = client.post("/api/import/run", headers=hdr, data=json.dumps(
    {"config_path": str(src / "configuration.nix"), "confirmed": True, "edit_mode": "x"}))
d = r.get_json()
check("Import erfolgreich, edit_mode=x", r.status_code == 200 and d.get("success")
      and d.get("edit_mode") == "x", (r.status_code, d))
unchanged("alle Dateien unverändert nach Import")
check("panel_default=x in config.json",
      config_manager.load_config_settings(cfg).get("panel_default") == "x")

# ── 3. Danach ändert nichts ──────────────────────────────────────────────────
print("3. Danach ändert nichts")
r = client.post("/api/categorize", headers=hdr, data="{}")
check("categorize läuft", r.status_code == 200, r.status_code)
unchanged("unverändert nach categorize")
r = client.get("/api/config", headers=hdr)
check("GET /api/config läuft", r.status_code == 200, r.status_code)
for rel in SOURCE:
    r = client.get(f"/api/file?path={rel}", headers={"X-CSRF-Token": token})
    dd = r.get_json() or {}
    check(f"GET /api/file {rel}: Text wie auf der Platte, Textmodus",
          r.status_code == 200 and dd.get("content") == SOURCE[rel]
          and dd.get("panel_mode") == "r",
          (r.status_code, dd.get("panel_mode"), (dd.get("content") or "")[:60]))
unchanged("unverändert nach GET /api/file")
form = client.get("/api/config", headers=hdr).get_json()
form.update({"_co_ready": True, "_co_path": "configuration.nix", "hostname": "anders"})
r = client.post("/api/config", headers=hdr, data=json.dumps(form))
check("Panel-Speichern antwortet", r.status_code in (200, 409), (r.status_code, r.get_json()))
unchanged("#p-Datei bleibt nach Panel-Speichern unverändert")

# ── 4. Speichern als Text ────────────────────────────────────────────────────
print("4. Speichern als Text")
edited = PANEL.replace('"profi-pc"', '"profi-pc2"')
r = client.post("/api/file", headers=hdr, data=json.dumps(
    {"files": [{"path": "configuration.nix", "content": edited}]}))
check("Speichern einer #p-configuration.nix erlaubt (kein ERR_MANAGED_FILE)",
      r.status_code == 200 and r.get_json().get("success"), (r.status_code, r.get_json()))
written = (cfg / "configuration.nix").read_text(encoding="utf-8")
check("Text geschrieben", '"profi-pc2"' in written)
check("#p-Markierung bleibt stehen", core.get_panel_mode(written) == "p",
      written.splitlines()[1] if len(written.splitlines()) > 1 else written)
(cfg / "configuration.nix").write_text(PANEL, encoding="utf-8")

# ── 5. Umschalten ────────────────────────────────────────────────────────────
print("5. Umschalten")
r = client.post("/api/file/panel-mode", headers=hdr, data=json.dumps(
    {"path": "modules/desktop.nix", "mode": "p"}))
check("aufs Panel: ERR_PRO_MODE", r.status_code == 400
      and r.get_json().get("error") == "ERR_PRO_MODE", (r.status_code, r.get_json()))
unchanged("Datei bleibt beim abgewiesenen Umschalten")
r = client.post("/api/file/panel-mode", headers=hdr, data=json.dumps(
    {"path": "modules/desktop.nix", "mode": "r"}))
check("aufs Textmodus: erlaubt, Datei bleibt",
      r.status_code == 200 and (cfg / "modules/desktop.nix").read_text(encoding="utf-8")
      == SOURCE["modules/desktop.nix"], (r.status_code, r.get_json()))

# ── 6. Einstellung ───────────────────────────────────────────────────────────
print("6. Einstellung")
for value, ok in (("p", True), ("r", True), ("x", True), ("pro", False), ("", False)):
    r = client.patch("/api/config/settings", headers=hdr,
                     data=json.dumps({"panel_default": value}))
    check(f"panel_default={value!r} {'angenommen' if ok else 'abgewiesen'}",
          (r.status_code == 200) == ok, (r.status_code, r.get_json()))
check("abgewiesener Wert ändert nichts",
      config_manager.load_config_settings(cfg).get("panel_default") == "x")

# ── 7. Oberfläche ────────────────────────────────────────────────────────────
print("7. Oberfläche")
save_js = (ROOT / "nico/static/js/save.js").read_text(encoding="utf-8")
ask = save_js[save_js.index("async function askImportEditMode"):]
ask = ask[:ask.index("\n}\n")]
modes = re.findall(r'data-mode="(\w*)"', ask)
check("Importfrage untereinander: Panel-Modus, Textmodus / Panel optional, ohne Panel, Abbrechen", modes == ["p", "r", "x", ""], modes)
check("Textmodus vorgewählt (Fenster)",
      re.search(r'class="btn-primary" data-mode="r"', ask) is not None)
check("Textmodus vorgewählt (Ablauf-Fenster)",
      re.search(r"value: 'r', primary: true", ask) is not None)
html = (ROOT / "nico/templates/index.html").read_text(encoding="utf-8")
# The select is built from settings_spec.py since step 4a (2026-12-26).
from nico import settings_spec  # noqa: E402
pd = settings_spec.BY_KEY["panel_default"]
check("Einstellungen: Auswahl p, r, x",
      [o[0] for o in pd["options"]] == ["p", "r", "x"] and pd["kind"] == "select")
check("Einstellungen: Zeile aus der Beschreibung", '{{ setting_row("panel_default") }}' in html)
check("alter Schalter entfernt", 'id="panel-default-toggle"' not in html)
check("Hinweiszeile über dem Editor vorhanden", 'id="pro-hint"' in html)
css = (ROOT / "nico/static/style.css").read_text(encoding="utf-8")
check("CSS: linke Spalte und Panel-Schalter im Profi-Modus weg",
      "body.pro-mode aside.settings-panel" in css and "body.pro-mode #panel-toggle" in css)

# Names (Martin, 2026-12-15): the three stages read the same in the import
# question and the settings, and the line for "no panel" says itself where
# to change it back – otherwise it sounds final.
for lang in ("de", "en", "es", "fr", "ja", "ru", "zh"):
    data = json.loads((ROOT / f"nico/static/lang/{lang}.json").read_text(encoding="utf-8"))
    same = all(data[f"importMode.{a}"] == data[f"admin.settings.panelDefault{b}"]
               for a, b in (("panel", "P"), ("raw", "R"), ("pro", "X")))
    check(f"{lang}: Knöpfe = Optionen der Einstellung", same)
    line = next((l for l in data["importMode.info"].split("\n")
                 if l.startswith(data["admin.settings.panelDefaultX"])), "")
    check(f"{lang}: Zeile „ohne Panel“ nennt den Weg zurück",
          data["admin.settings.panelDefault"] in line, line)

print("\n" + ("ALLE PRÜFUNGEN BESTANDEN" if not fails else f"FEHLGESCHLAGEN: {fails}"))
sys.exit(1 if fails else 0)
