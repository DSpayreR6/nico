#!/usr/bin/env python3
"""Textmodus: neue Verschachtelung wird erfragt, Hochladen wie im Formular (2026-12-06).

Anlass: Revisionsbefund T15 (drei Schreibwege im Textmodus mit verschiedenen
Regeln) nachgeprüft. Übrig war ein benutzter Weg, POST /api/file, ohne
Verschachtelungsprüfung und ohne Hochladen nach dem Speichern – beides hatte
nur der zweite Weg POST /api/file/<pfad>, den seit dem 2026-11-20 (24571f9)
niemand mehr aufrief. Gemessen: ein neu verschachtelter Nix-Brick wurde im
Textmodus ohne Rückfrage gespeichert. Ein innerer Brick verschwindet aus
NiCo und stirbt mit dem äußeren (b60eaec, 2026-09-16).

Geprüft wird:
  1. neue Verschachtelung: 409 ERR_BRICK_NESTED mit Fundstelle, nichts geschrieben
  2. mit force: geschrieben und gemeldet
  3. Verschachtelung lag schon auf der Platte: geschrieben und gemeldet
  4. mehrere Dateien: eine abgelehnte sperrt alle, keine halb gespeichert
  5. push_after_save wird gerufen und seine Felder kommen an – seit der
     Revision 2026-12-19 (Befund 02) erst nach einem Sicherungspunkt, also
     in einem Git-Repository (core.checkpoint_after_write)
  6. POST /api/file/<pfad> gibt es nicht mehr
  7. ein normales Speichern ohne Verschachtelung bleibt, wie es war

Lauf: nix-shell shell.nix --run "python testing/routes/test_raw_write_nested.py"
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
(cfg / "config.json").write_text(json.dumps({"hosts_dir": "hosts"}), encoding="utf-8")
(cfg / "configuration.nix").write_text("{ ... }: { }\n", encoding="utf-8")
import subprocess  # noqa: E402
for _a in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", "start"]):
    subprocess.run(["git", *_a], cwd=cfg, capture_output=True)

from nico import core, server  # noqa: E402

fails = []


def check(label, cond, got=None):
    print(("  OK   " if cond else "  FAIL ") + label
          + ("" if cond or got is None else f"  (war: {got})"))
    if not cond:
        fails.append(label)


PLAIN = "{ ... }: {\n# <brick: SERV / #1 aussen>\n  a = 1;\n# </brick: aussen>\n}\n"
NESTED = ("{ ... }: {\n# <brick: SERV / #1 aussen>\n  a = 1;\n"
          "# <brick: SERV / #2 innen>\n  b = 2;\n# </brick: innen>\n"
          "# </brick: aussen>\n}\n")
NESTED_MORE = NESTED.replace("  b = 2;", "  b = 3;")

pushes = []


def fake_push(nixos_dir):
    pushes.append(nixos_dir)
    return {"pushed": False, "push_error": "", "push_error_code": ""}


core.push_after_save = fake_push    # called by core.checkpoint_after_write

app = server.create_app()
c = app.test_client()
csrf = re.search(r'name="csrf-token" content="([^"]+)"', c.get("/").get_data(as_text=True)).group(1)
H = {"X-CSRF-Token": csrf}
f = cfg / "extra.nix"
g = cfg / "zweite.nix"


def save(items, **extra):
    return c.post("/api/file", json={"files": items, **extra}, headers=H)


print("1. Neue Verschachtelung wird erfragt")
f.write_text(PLAIN, encoding="utf-8")
r = save([{"path": "extra.nix", "content": NESTED}])
d = r.get_json() or {}
check("409 ERR_BRICK_NESTED", r.status_code == 409 and d.get("error") == "ERR_BRICK_NESTED", (r.status_code, d))
check("nennt Datei und inneren Brick",
      any(n.get("file") == "extra.nix" and n.get("inner") == "innen" for n in d.get("nested", [])), d)
check("nichts geschrieben", f.read_text(encoding="utf-8") == PLAIN)

print("2. Mit force wird geschrieben")
pushes.clear()
r = save([{"path": "extra.nix", "content": NESTED}], force=True)
d = r.get_json() or {}
check("200 success", r.status_code == 200 and d.get("success") is True, (r.status_code, d))
check("auf der Platte", f.read_text(encoding="utf-8") == NESTED)
check("Verschachtelung gemeldet", any(n.get("inner") == "innen" for n in d.get("nested", [])), d)

print("3. Lag schon auf der Platte: geschrieben und gemeldet")
r = save([{"path": "extra.nix", "content": NESTED_MORE}])
d = r.get_json() or {}
check("ohne force geschrieben", r.status_code == 200 and f.read_text(encoding="utf-8") == NESTED_MORE,
      (r.status_code, d))
check("trotzdem gemeldet", bool(d.get("nested")), d)

print("4. Mehrere Dateien: alle oder keine")
f.write_text(PLAIN, encoding="utf-8")
g.write_text("{ ... }: { }\n", encoding="utf-8")
r = save([{"path": "zweite.nix", "content": "{ ... }: { x = 1; }\n"},
          {"path": "extra.nix", "content": NESTED}])
check("abgelehnt", r.status_code == 409, r.status_code)
check("die erste Datei blieb unverändert", g.read_text(encoding="utf-8") == "{ ... }: { }\n")

print("5. Hochladen wie im Formular")
pushes.clear()
r = save([{"path": "zweite.nix", "content": "{ ... }: { x = 2; }\n"}])
d = r.get_json() or {}
check("push_after_save gerufen", len(pushes) == 1, pushes)
check("seine Felder in der Antwort", "pushed" in d and "push_error" in d, d)

print("6. Der tote Weg ist weg")
r = c.post("/api/file/extra.nix", json={"content": NESTED}, headers=H)
check("POST /api/file/<pfad> nicht mehr da", r.status_code in (404, 405), r.status_code)

print("7. Normales Speichern")
r = save([{"path": "extra.nix", "content": PLAIN.replace("a = 1", "a = 5")}])
d = r.get_json() or {}
check("200, keine Meldung", r.status_code == 200 and not d.get("nested"), (r.status_code, d))

print()
if fails:
    print("FEHLGESCHLAGEN:", fails)
    sys.exit(1)
print("ALLE PRÜFUNGEN BESTANDEN")
