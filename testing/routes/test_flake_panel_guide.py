#!/usr/bin/env python3
"""Fremde flake.nix: Grund in Worten und Anleitung in der Hilfe (Martin, 2026-12-06).

Statt fremde Flakes nachzubauen, bleibt eine flake.nix, die NiCo nicht
abbilden kann, im Textmodus; das Panel nennt den Teil, der nicht passt, und
verlinkt die Hilfe „Fremde flake.nix panel-fähig machen“ mit Zielform,
Beispiel und Text für eine KI.

Geprüft wird:
  1. Das Beispiel aus der Hilfe besteht flake_unmappable – ändert sich der
     Generator, schlägt dieser Test an und die Hilfe kann nicht still
     veralten; dazu nix-instantiate --parse, wenn vorhanden
  2. unmappable_reason nennt für flake.nix den Teil (top, inputs, input:…,
     outputs, hosts), für passende Dateien nichts
  3. die Route /api/file liefert den Grund mit
  4. Hilfe: Kapitel mit Anker und KI-Text in allen sieben Hilfedateien,
     Beispiel überall gleich; Panel-Texte in allen sieben Sprachen; Link im Panel (Ziel prüft test_help_links.py)

Lauf: nix-shell shell.nix --run "python testing/routes/test_flake_panel_guide.py"
"""
import html, json, os, re, shutil, subprocess, sys, tempfile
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
(cfg / "configuration.nix").write_text("{ ... }: { }\n", encoding="utf-8")

from nico import core, server  # noqa: E402
from nico.importer import flake_unmappable  # noqa: E402

fails = []
def check(label, cond, got=None):
    print(("  OK   " if cond else "  FAIL ") + label + ("" if cond or got is None else f"  (war: {got})"))
    if not cond: fails.append(label)

# Since 2026-12-19 one help file per language; de is the reference.
HELP_DIR = ROOT / "nico" / "templates" / "help"
HELPS = {l: (HELP_DIR / f"{l}.html").read_text(encoding="utf-8")
         for l in ("de", "en", "es", "fr", "ja", "ru", "zh")}
HELP = HELPS["de"]
EXAMPLE_RE = r'<pre class="help-code" id="help-flake-example"><code>(.*?)</code></pre>'

print("1. Beispiel aus der Hilfe")
m = re.search(EXAMPLE_RE, HELP, re.S)
check("Beispiel gefunden", m is not None)
example = html.unescape(m.group(1)) if m else ""
check("besteht flake_unmappable", flake_unmappable(example) is None, flake_unmappable(example))
if shutil.which("nix-instantiate"):
    r = subprocess.run(["nix-instantiate", "--parse", "-"], input=example, capture_output=True, text=True)
    check("gültiges Nix", r.returncode == 0, r.stderr[-200:])

print("2. Grund je Teil")
FOREIGN = {
    "top": example.replace("  outputs =", "  nixConfig = { };\n  outputs =", 1),
    # Each variant is valid Nix – otherwise NiCo reports a syntax error first.
    "outputs": example.replace("outputs = { self, nixpkgs, home-manager, sops-nix, ... }:",
                               "outputs = { self, nixpkgs, home-manager, sops-nix, ... }@inputs:", 1),
    "hosts": example.replace("    };\n  };\n}", "      vm = self.nixosConfigurations.laptop;\n    };\n  };\n}", 1),
    # home-manager on another release than the channel: NiCo would write the
    # one matching the channel, so it must not take the input over.
    "input:home-manager": example.replace("home-manager/release-25.11", "home-manager/release-25.05", 1),
    "input:nixos-hardware": example.replace(
        "    sops-nix = {", '    nixos-hardware.url = "github:NixOS/nixos-hardware/master";\n    sops-nix = {', 1),
}
for want, text in FOREIGN.items():
    (cfg / "flake.nix").write_text(text, encoding="utf-8")
    r = core.unmappable_reason(str(cfg), "flake.nix", text)
    check(f"{want}: Teil genannt", r == {"kind": "structure", "file": "flake", "part": want}, r)
(cfg / "flake.nix").write_text(example, encoding="utf-8")
check("passende flake.nix: kein Grund", core.unmappable_reason(str(cfg), "flake.nix", example) is None)

print("3. Route")
(cfg / "flake.nix").write_text(FOREIGN["outputs"], encoding="utf-8")
c = server.create_app().test_client()
page = c.get("/").get_data(as_text=True)
csrf = re.search(r'<meta name="csrf-token" content="([^"]+)"', page).group(1)
d = c.get("/api/file?path=flake.nix", headers={"X-CSRF-Token": csrf}).get_json() or {}
check("unmappable mit Teil", d.get("unmappable") and (d.get("unmappable_reason") or {}).get("part") == "outputs",
      {k: d.get(k) for k in ("unmappable", "unmappable_reason")})

print("4. Texte")
for lang, text in HELPS.items():
    check(f"{lang}: Kapitel mit Anker k4-flake-panel", 'id="k4-flake-panel"' in text)
    pre_ai = re.search(r'<pre class="help-code">(.*?)</pre>', text, re.S)
    check(f"{lang}: KI-Text", bool(pre_ai) and "nixosSystem" in html.unescape(pre_ai.group(1)))
    m_l = re.search(EXAMPLE_RE, text, re.S)
    check(f"{lang}: Beispiel gleich wie de", bool(m_l) and html.unescape(m_l.group(1)) == example)
KEYS = ["sidebar.unmappableFlake", "sidebar.unmappableFlake.top", "sidebar.unmappableFlake.description",
        "sidebar.unmappableFlake.inputs", "sidebar.unmappableFlake.input", "sidebar.unmappableFlake.outputs",
        "sidebar.unmappableFlake.hosts", "sidebar.unmappableFlakeHelp"]
for p in sorted((ROOT / "nico" / "static" / "lang").glob("*.json")):
    data = json.loads(p.read_text(encoding="utf-8"))
    check(f"{p.stem}: alle Schlüssel", not [k for k in KEYS if not data.get(k)])
index = (ROOT / "nico" / "templates" / "index.html").read_text(encoding="utf-8")
check("Link im Panel", 'href="/help#k4-flake-panel"' in index)

print()
if fails:
    print("FEHLGESCHLAGEN:", fails)
    sys.exit(1)
print("ALLE PRÜFUNGEN BESTANDEN")
