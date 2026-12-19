#!/usr/bin/env python3
"""Sicherungspunkte ehrlich melden (Revision 2026-12-19, Befunde 01 und 02).

01  Die Einrichtung des Repositorys (git_manager.init_repo) nahm mit
    `git add -A` alles in den ersten Sicherungspunkt – auch private Dateien,
    bevor die Fremddatei-Abfrage je fragen konnte. Jetzt dieselbe Vormerkung
    wie bei jedem Sicherungspunkt: bei aktivem Schutz nur Config-Dateien.

02  Jeder Schreibweg rief auto_commit und warf das Ergebnis weg. Scheiterte
    der Sicherungspunkt, meldete das Formular den alten Stand als
    „unverändert“ und lud trotzdem hoch. Jetzt (core.checkpoint_after_write):
    Fehler gemeldet (Feld und Kopfzeile), kein Hochladen, kein „unverändert“.
    `commit: false` lädt ebenfalls nicht hoch.

Den Git-Fehler stellt eine liegengebliebene `.git/index.lock` nach – so
scheitert git auch im echten Leben (abgebrochener Lauf, zweites Programm).

Lauf: nix-shell shell.nix --run "python testing/routes/test_checkpoint_honest.py"
"""
import json
import os
import re
import subprocess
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
    json.dumps({"nixos_config_dir": str(cfg), "language": "de", "git_sync": True}),
    encoding="utf-8")

from nico import config_manager, generator, git_manager, server  # noqa: E402

FAILS = []
def check(name, cond, detail=""):
    print(("  OK   " if cond else "  FAIL ") + name + ("" if cond else f"  [{detail}]"))
    if not cond:
        FAILS.append(name)

def git(*args, cwd=cfg):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)


print("01. Erster Sicherungspunkt ohne Fremddateien")
fresh = Path(tempfile.mkdtemp(prefix="nico-init-"))
(fresh / "configuration.nix").write_text("{ ... }:\n{\n}\n", encoding="utf-8")
(fresh / "flake.lock").write_text("{}\n", encoding="utf-8")
(fresh / "tagebuch.txt").write_text("privat\n", encoding="utf-8")
ok, msg = git_manager.init_repo(str(fresh))
check("init_repo meldet Erfolg", ok, msg)
tracked = git("ls-files", cwd=fresh).stdout.split()
check("configuration.nix im ersten Sicherungspunkt", "configuration.nix" in tracked, tracked)
check("flake.lock im ersten Sicherungspunkt", "flake.lock" in tracked, tracked)
check("tagebuch.txt NICHT in der Historie", "tagebuch.txt" not in tracked, tracked)
check("tagebuch.txt bleibt für die Fremddatei-Abfrage",
      "tagebuch.txt" in git_manager.list_untracked_foreign(str(fresh)))

off = Path(tempfile.mkdtemp(prefix="nico-init-off-"))
(off / "configuration.nix").write_text("{ ... }:\n{\n}\n", encoding="utf-8")
(off / "notiz.txt").write_text("x\n", encoding="utf-8")
(off / "config.json").write_text(json.dumps({"git_foreign_guard": False}), encoding="utf-8")
ok, _ = git_manager.init_repo(str(off))
check("Schutz aus: alles aufgenommen wie bisher",
      ok and "notiz.txt" in git("ls-files", cwd=off).stdout.split())

locked = Path(tempfile.mkdtemp(prefix="nico-init-lock-"))
(locked / "configuration.nix").write_text("{ ... }:\n{\n}\n", encoding="utf-8")
git("init", "-q", cwd=locked)
(locked / ".git" / "index.lock").write_text("", encoding="utf-8")
# is_git_repo is true now, so call the staging as init_repo does after `git init`
ok, msg = git_manager.init_repo(str(locked))
check("Git-Fehler bei der Einrichtung wird gemeldet", not ok and msg, msg)


print("\n02. Fehlgeschlagener Sicherungspunkt")
(cfg / "config.json").write_text(json.dumps(
    {"hosts_dir": "hosts", "hm_dir": "home", "push_after_save": True}), encoding="utf-8")
config_manager.save_config(str(cfg), {"hostname": "vm", "username": "nico"})
(cfg / "configuration.nix").write_text(
    generator.generate_configuration_nix({"hostname": "vm", "username": "nico"}), encoding="utf-8")
(cfg / "extra.nix").write_text("{ ... }:\n{\n}\n", encoding="utf-8")
for a in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", "start"]):
    git(*a)

pushes = []
_real_git_push = git_manager.git_push
git_manager.git_push = lambda d: (pushes.append(d), (True, "", ""))[1]

app = server.create_app()
client = app.test_client()
page = client.get("/").get_data(as_text=True)
m = re.search(r'<meta name="csrf-token" content="([^"]+)"', page)
hdr = {"X-CSRF-Token": m.group(1) if m else "", "Content-Type": "application/json"}

def post(url, body):
    r = client.post(url, headers=hdr, data=json.dumps(body))
    return r, r.get_json()

lock = cfg / ".git" / "index.lock"

def raw_save(text):
    d = client.get("/api/file?path=extra.nix", headers=hdr).get_json()
    return post("/api/file", {"files": [{"path": "extra.nix", "content": text,
                                         "base": d.get("_base")}]})

print("  Textmodus-Speichern mit Git-Fehler")
lock.write_text("", encoding="utf-8")
head = git("rev-parse", "HEAD").stdout
resp, r = raw_save("{ ... }:\n{\n  # neu\n}\n")
check("Datei geschrieben", r.get("success") is True and "# neu" in (cfg / "extra.nix").read_text(), r)
check("checkpoint_error gemeldet", bool(r.get("checkpoint_error")), r)
check("Kopfzeile X-NiCo-Checkpoint-Error gesetzt",
      bool(resp.headers.get("X-NiCo-Checkpoint-Error")))
check("nicht hochgeladen", not pushes and "pushed" not in r, pushes)
check("kein neuer Sicherungspunkt", git("rev-parse", "HEAD").stdout == head)

print("  Formular-Schreiben mit Git-Fehler")
resp, r = post("/api/write", {})
check("Schreiben meldet Erfolg für die Datei", r.get("success") is True, r)
check("checkpoint_error gemeldet", bool(r.get("checkpoint_error")), r)
check("kein falsches „unverändert“", "unchanged" not in r, r.get("unchanged"))
check("nicht hochgeladen", not pushes, pushes)

print("  Ohne Git-Fehler")
lock.unlink()
resp, r = raw_save("{ ... }:\n{\n  # neu, zweiter Stand\n}\n")
check("kein checkpoint_error", "checkpoint_error" not in r, r)
check("keine Kopfzeile", resp.headers.get("X-NiCo-Checkpoint-Error") is None)
check("Sicherungspunkt angelegt", git("rev-parse", "HEAD").stdout != head)
check("hochgeladen (beide Schalter an)", len(pushes) == 1 and r.get("pushed") is True, r)

pushes.clear()
resp, r = post("/api/write", {})
resp, r = post("/api/write", {})
check("Zweites Schreiben ohne Änderung: „unverändert“", bool(r.get("unchanged")), r)

pushes.clear()
resp, r = post("/api/write", {"commit": False})
check("commit: false – nicht hochgeladen", not pushes and "pushed" not in r, r)

print("  auto_commit selbst")
lock.write_text("", encoding="utf-8")
(cfg / "extra.nix").write_text("{ ... }:\n{\n  # dritter\n}\n", encoding="utf-8")
ok, msg, _ = git_manager.auto_commit(str(cfg))
check("auto_commit meldet den Fehler", not ok and msg, msg)
lock.unlink()
git_manager.auto_commit(str(cfg))

print("\n02b. Größenlimit (Codex-Nachprüfung 2026-12-19, Restbefund)")
git_manager.MAX_STAGE_BYTES = 1000            # the 50 MiB limit, scaled down
print("  nur eine neue, zu große Datei")
(cfg / "gross.nix").write_text("{ }\n" + "# x\n" * 400, encoding="utf-8")
pushes.clear()
resp, r = post("/api/write", {})
check("Datei ausgelassen und genannt", r.get("skipped_large") == ["gross.nix"], r)
check("als unvollständig gemeldet", r.get("checkpoint_incomplete") is True, r)
check("kein falsches „unverändert“", "unchanged" not in r, r.get("unchanged"))
check("nicht hochgeladen", not pushes and "pushed" not in r, pushes)
check("Kopfzeile nennt die Datei",
      "gross.nix" in (resp.headers.get("X-NiCo-Checkpoint-Skipped") or ""), dict(resp.headers))
print("  zu große Datei und eine kleine Änderung (Textmodus)")
head = git("rev-parse", "HEAD").stdout
resp, r = raw_save("{ ... }:\n{\n  # klein geändert\n}\n")
check("kleine Änderung gesichert", git("rev-parse", "HEAD").stdout != head)
check("gross.nix nicht in der Historie", "gross.nix" not in git("ls-files").stdout)
check("Auslassung gemeldet", r.get("skipped_large") == ["gross.nix"]
      and "gross.nix" in (resp.headers.get("X-NiCo-Checkpoint-Skipped") or ""), r)
check("nicht hochgeladen", not pushes and "pushed" not in r, pushes)

print("\n02c. Hochladen nach dem Rebuild (Codex-Nachprüfung 2026-12-19, zweite Runde)")
from urllib.parse import unquote  # noqa: E402
git_manager.git_push = _real_git_push
remote = Path(tempfile.mkdtemp(prefix="nico-remote-"))
subprocess.run(["git", "init", "-q", "--bare", str(remote)], check=True)
git("remote", "add", "origin", str(remote))
branch = git("rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
git("push", "-q", "-u", "origin", branch)
def remote_head():
    return subprocess.run(["git", "rev-parse", branch], cwd=remote,
                          capture_output=True, text=True).stdout.strip()
before = remote_head()
(cfg / "extra.nix").write_text("{ ... }:\n{\n  # vor dem Rebuild\n}\n", encoding="utf-8")
resp, r = post("/api/git/commit-push", {"label": "NiCo: rebuild succeeded", "auto": True})
check("automatisch: nicht hochgeladen", remote_head() == before, r)
check("… gemeldet als ERR_CHECKPOINT_INCOMPLETE",
      r.get("success") is False and r.get("error_code") == "ERR_CHECKPOINT_INCOMPLETE"
      and "gross.nix" in (r.get("message") or ""), r)
hdr_info = json.loads(unquote(resp.headers.get("X-NiCo-Checkpoint-Skipped") or "{}"))
check("… Kopfzeile nennt die Datei, nicht hochgeladen",
      hdr_info.get("files") == ["gross.nix"] and hdr_info.get("pushed") is False, hdr_info)
resp, r = post("/api/git/commit-push", {"label": "von Hand"})
check("von Hand: hochgeladen", r.get("success") is True and remote_head() != before, r)
hdr_info = json.loads(unquote(resp.headers.get("X-NiCo-Checkpoint-Skipped") or "{}"))
check("… Kopfzeile sagt: ohne diese Datei hochgeladen", hdr_info.get("pushed") is True, hdr_info)
check("gross.nix nie auf dem Remote", "gross.nix" not in subprocess.run(
    ["git", "ls-tree", "-r", "--name-only", branch], cwd=remote, capture_output=True, text=True).stdout)

print("\n02d. Viele ausgelassene Dateien: Kopfzeile bleibt gültiges JSON")
for i in range(21):
    (cfg / f"{'sehr-langer-dateiname-' * 4}{i:02d}.nix").write_text("{ }\n" + "# x\n" * 400,
                                                                     encoding="utf-8")
resp, r = post("/api/write", {})
raw = resp.headers.get("X-NiCo-Checkpoint-Skipped") or ""
try:
    info = json.loads(unquote(raw))
except ValueError as exc:
    info = {"error": str(exc)}
check("gültiges JSON", "files" in info, raw[:120])
check("ganze Namen + Anzahl der übrigen = alle 22",
      len(info.get("files", [])) + info.get("more", 0) == 22
      and all(f.endswith(".nix") for f in info.get("files", [])), info)
check("Kopfzeile unter 4 KB", len(raw) < 4096, len(raw))

print()
if FAILS:
    print(f"{len(FAILS)} FEHLER")
    sys.exit(1)
print("Alle Prüfungen bestanden.")
