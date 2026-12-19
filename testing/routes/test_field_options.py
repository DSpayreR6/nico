"""Test: Zuordnung Panel-Feld → NixOS-Option für das ⓘ an den Feldern
(nico/static/data/field_options.json, Martin 2026-12-19).

Geprüft, ohne Nix:
  1. Die Datei ist gültiges JSON; jeder Wert ist ein Pfad, eine Liste von
     Pfaden oder (Auswahlfeld) eine Zuordnung Wert → Pfad(e).
  2. Jedes Feld gibt es im Panel (index.html), und bei einem Auswahlfeld
     jeden genannten Wert als <option>.
  3. Jeder Pfad sieht aus wie ein Optionspfad.
  4. Jede Option, die der Generator für ein Feld schreibt und die in
     option_paths.json steht, ist hier einem Feld zugeordnet – oder bewusst
     ausgelassen (NOT_MAPPED).

Ob NixOS die Pfade kennt, prüfte am 2026-12-19 eine Auswertung gegen eine
echte Config (alle bis auf den alten Cinnamon-Namen, daher die Liste dort).

Lauf: nix-shell shell.nix --run "python testing/routes/test_field_options.py"
"""
import json, pathlib, re, sys

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
MAP = json.loads((ROOT / "nico" / "static" / "data" / "field_options.json").read_text(encoding="utf-8"))
HTML = (ROOT / "nico" / "templates" / "index.html").read_text(encoding="utf-8")
WRITTEN = json.loads((ROOT / "testing" / "routes" / "option_paths.json").read_text(encoding="utf-8"))

# Written by the generator, but no single panel field stands for them.
NOT_MAPPED = {
    "environment.systemPackages": "Paketliste, kein Feld mit Beschriftung",
    "programs.appimage.binfmt": "Teil von „AppImage“, kein eigenes Feld",
    "services.displayManager.autoLogin": "Elternpfad; das Feld zeigt autoLogin.user",
    "services.pulseaudio.enable": "wird nur abgeschaltet, wenn PipeWire an ist",
    "services.xserver.enable": "folgt aus der Desktop-Wahl, kein eigenes Feld",
    "services.xserver.xkb.variant": "Teil von „Tastaturlayout“",
}

fails = []
def check(label, cond, got=None):
    print(("  OK   " if cond else "  FAIL ") + label + ("" if cond or got is None else f"  (war: {got})"))
    if not cond:
        fails.append(label)

_PATH = re.compile(r"^[A-Za-z_][\w-]*(?:\.[A-Za-z_][\w-]*)+$")

def paths(v):
    if isinstance(v, str):
        return [v]
    if isinstance(v, list):
        return list(v)
    return [p for x in v.values() for p in paths(x)]

print("1./3. Form und Pfade")
fields = {k: v for k, v in MAP.items() if not k.startswith("_")}
check("über 70 Felder zugeordnet", len(fields) > 70, len(fields))
shape = [k for k, v in fields.items()
         if not (isinstance(v, str) or (isinstance(v, list) and v and all(isinstance(x, str) for x in v))
                 or (isinstance(v, dict) and v and all(isinstance(x, (str, list)) for x in v.values())))]
check("jeder Wert: Pfad, Liste oder Wert → Pfad", not shape, shape)
bad = sorted({p for v in fields.values() for p in paths(v) if not _PATH.match(p)})
check("jeder Pfad sieht aus wie ein Optionspfad", not bad, bad)

print("2. Felder und Werte im Panel")
missing = [k for k in fields if f'id="{k}"' not in HTML]
check("jedes Feld gibt es in index.html", not missing, missing)
for k, v in fields.items():
    if not isinstance(v, dict):
        continue
    m = re.search(rf'<select[^>]*id="{k}".*?</select>', HTML, re.S)
    vals = set(re.findall(r'<option value="([^"]*)"', m.group(0))) if m else set()
    check(f"{k}: alle Werte sind Auswahl-Werte", set(v) <= vals, sorted(set(v) - vals))

print("4. Was der Generator schreibt, ist zugeordnet")
mapped = {p for v in fields.values() for p in paths(v)}
open_ = sorted(p for p in WRITTEN if p not in mapped and p not in NOT_MAPPED)
check("keine geschriebene Option ohne Feld-ⓘ", not open_, open_)

print("\n" + ("ALLE PRÜFUNGEN BESTANDEN" if not fails else f"FEHLGESCHLAGEN: {fails}"))
sys.exit(1 if fails else 0)
