#!/usr/bin/env python3
"""Fortschrittszahlen eines Rebuilds (Martin, 2026-12-30, Textkonsole eines
Servers): gebaut, kopiert, geladen, noch zu laden – die Zeile, die Nix selbst
unten auf der Konsole führt.

  1. Server: aus den Protokollzeilen von Nix werden kopierte Pfade (Aktivität
     103) und die geplante Downloadgröße (Ergebnis 106) gelesen; mehrere
     Nix-Aufrufe zählen zusammen. Zeilenform aus einem echten Lauf
     (`nix build nixpkgs#hello` in einen leeren Store, 2026-12-30).
  2. NiCo Terminal: BuildProgress macht daraus eine Zeile; Summen
     schrumpfen nicht, global_progress geht vor.

`sudo` ist durch ein Skript ersetzt, das nur diese Zeilen ausgibt.

Lauf: nix-shell shell.nix --run "python testing/routes/test_rebuild_progress.py"
"""
import json
import os
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
tmp = Path(tempfile.mkdtemp(prefix="nico-prog-"))
for k, d in (("XDG_CONFIG_HOME", "xdg"), ("XDG_CACHE_HOME", "cache"),
             ("XDG_RUNTIME_DIR", "run"), ("XDG_STATE_HOME", "state")):
    (tmp / d).mkdir()
    os.environ[k] = str(tmp / d)
cfg = tmp / "cfg"
cfg.mkdir()
(cfg / "configuration.nix").write_text("{ ... }: { }\n", encoding="utf-8")
(tmp / "xdg/nico").mkdir()
(tmp / "xdg/nico/settings.json").write_text(json.dumps(
    {"nixos_config_dir": str(cfg), "language": "de", "git_sync": False,
     "prefetch_dry_run": False}), encoding="utf-8")


def start(i, kind):
    return {"action": "start", "id": i, "level": 0, "parent": 0, "text": "", "type": kind}


def result(i, kind, *fields):
    return {"action": "result", "fields": list(fields), "id": i, "type": kind}


LOG = [start(1, 102), start(2, 103), start(3, 104),
       result(1, 106, 101, 0), result(1, 106, 100, 279592),
       result(1, 106, 101, 9092598),
       result(3, 105, 0, 3, 1, 0),
       start(4, 101), result(4, 105, 2083096, 2083096, 0, 0), {"action": "stop", "id": 4},
       result(2, 105, 1, 5, 1, 0), result(2, 105, 5, 5, 0, 0),
       {"action": "stop", "id": 2}, {"action": "stop", "id": 1},
       # the second nix call of the same rebuild
       start(11, 102), start(12, 103), result(11, 106, 101, 1000000),
       result(12, 105, 2, 4, 1, 0)]
(tmp / "bin").mkdir()
(tmp / "log").write_text("".join(f"@nix {json.dumps(x)}\n" for x in LOG), encoding="utf-8")
fake = tmp / "bin/sudo"
fake.write_text(f"#!/bin/sh\nwhile IFS= read -r l; do printf '%s\\n' \"$l\"; done < {tmp}/log\n")
fake.chmod(0o755)
os.environ["PATH"] = f"{tmp}/bin:{os.environ['PATH']}"

import shutil  # noqa: E402
assert shutil.which("sudo") == str(fake)       # never the real one
from nico.server import create_app  # noqa: E402

fails = []


def check(label, cond, got=None):
    print(("  OK   " if cond else "  FAIL ") + label + ("" if cond or got is None else f"  (war: {got})"))
    if not cond:
        fails.append(label)


print("1. Server")
app = create_app()
app.config["TESTING"] = True
c = app.test_client()
token = re.search(r'name="csrf-token" content="([^"]+)"', c.get("/").get_data(as_text=True)).group(1)
r = c.post("/api/rebuild/start", json={"mode": "test", "force": True},
           headers={"X-CSRF-Token": token})
check("gestartet", r.status_code == 200, r.get_data(as_text=True))
raw = c.get(f"/api/rebuild/stream?token={token}&from=0").get_data(as_text=True)
events = [json.loads(ln[6:]) for ln in raw.splitlines() if ln.startswith("data: ")]
dl = [e for e in events if e.get("type") == "dl_progress"]
check("geplante Größe vor dem ersten Download bekannt",
      dl and dl[0]["done"] == 0 and dl[0]["expected"] == 9092598, dl[:1])
check("5 von 5 kopiert", any((e.get("copied_done"), e.get("copied_total")) == (5, 5) for e in dl), dl)
last = dl[-1] if dl else {}
check("zweiter Nix-Aufruf zählt dazu", (last.get("copied_done"), last.get("copied_total")) == (7, 9)
      and last.get("expected") == 10092598 and last.get("done") == 2083096, last)

print("\n2. Zeile im Terminal")
from nico.terminal.app import BuildProgress  # noqa: E402
bp = BuildProgress()
check("anfangs leer", bp.line() == "", bp.line())
bp.feed({"type": "prefetch_pending"})
check("Größe wird ermittelt", bp.line() == "Downloadgröße wird ermittelt …", bp.line())
for ev in events:
    bp.feed(ev)
check("alle Zahlen", bp.line() == "0 von 3 gebaut · 7 von 9 kopiert · geladen 2.0 MB · noch 7.6 MB", bp.line())
bp.feed({"type": "dl_progress", "done": 2083096, "expected": 100, "copied_done": 7, "copied_total": 8})
check("Summen schrumpfen nicht", "7 von 9 kopiert" in bp.line() and "noch 7.6 MB" in bp.line(), bp.line())
check("Ausgabezeilen sind keine Zahlen", bp.feed({"type": "output", "line": "x"}) is False)
bp.feed({"type": "global_progress", "built_done": 4, "built_total": 12})
bp.feed({"type": "progress", "done": 1, "total": 99})
check("global_progress geht vor", bp.line().startswith("4 von 12 gebaut"), bp.line())

print("\n" + ("ALLE PRÜFUNGEN BESTANDEN" if not fails else f"FEHLGESCHLAGEN: {len(fails)}"))
sys.exit(1 if fails else 0)
