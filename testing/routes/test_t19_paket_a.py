#!/usr/bin/env python3
"""Revisionsbefund T19, Paket A (Entscheidungen Martin 2026-12-06).

  2. „Lokalen Stand erzwungen hochladen“ mit --force-with-lease: Hat ein
     anderer Rechner seit dem letzten Holen hochgeladen, lehnt git ab
     (REMOTE_CHANGED) und dessen Commit bleibt erhalten.
  3. Die Herkunft user@rechner steht pro NiCo-Commit, nichts wird mehr in
     .git/config geschrieben; ein selbst gesetztes Profil bleibt.
  4./5. Texte: Reflog-Hinweis bei „Sicherung entfernen“, Anfangspasswort,
     Meldung REMOTE_CHANGED – in allen sieben Sprachen.

Echte git-Repositorys in Temp-Verzeichnissen: ein „Remote“ (bare) und
zwei Klone als zwei Rechner.

Lauf: nix-shell shell.nix --run "python testing/routes/test_t19_paket_a.py"
"""
import json
import os
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
os.environ["XDG_CONFIG_HOME"] = tempfile.mkdtemp(prefix="nico-xdg-")

from nico import git_manager as gm  # noqa: E402

fails = []


def check(label, cond, got=None):
    print(("  OK   " if cond else "  FAIL ") + label
          + ("" if cond or got is None else f"  (war: {got})"))
    if not cond:
        fails.append(label)


def git(*args, cwd):
    r = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
                       cwd=cwd, capture_output=True, text=True)
    return r.stdout.strip()


base = Path(tempfile.mkdtemp(prefix="nico-t19-"))
remote = base / "remote.git"
subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(remote)], check=True)
seed = base / "seed"
seed.mkdir()
git("init", "-q", "-b", "main", cwd=seed)
(seed / "configuration.nix").write_text("{ ... }: { }\n", encoding="utf-8")
git("add", "-A", cwd=seed)
git("commit", "-qm", "start", cwd=seed)
git("remote", "add", "origin", str(remote), cwd=seed)
git("push", "-q", "-u", "origin", "main", cwd=seed)

a = base / "desktop"
b = base / "laptop"
for d in (a, b):
    subprocess.run(["git", "clone", "-q", str(remote), str(d)], check=True)

print("3. Herkunft pro Commit, nichts in .git/config")
(a / "configuration.nix").write_text("{ ... }: { a = 1; }\n", encoding="utf-8")
ok, msg, _ = gm.auto_commit(str(a), label="NiCo: test")
check("Sicherungspunkt angelegt", ok, msg)
user = os.environ.get("USER") or os.environ.get("LOGNAME") or "nico"
want = f"{user}@{socket.gethostname()}"
check("Autor ist user@rechner", git("log", "-1", "--format=%ae", cwd=a) == want,
      git("log", "-1", "--format=%ae", cwd=a))
check("Committer ist user@rechner", git("log", "-1", "--format=%ce", cwd=a) == want)
cfg_text = (a / ".git" / "config").read_text(encoding="utf-8")
check("kein [user] in .git/config", "[user]" not in cfg_text, cfg_text)
subprocess.run(["git", "config", "user.email", "eigen@example.org"], cwd=a, check=True)
subprocess.run(["git", "config", "user.name", "Eigener Name"], cwd=a, check=True)
(a / "configuration.nix").write_text("{ ... }: { a = 2; }\n", encoding="utf-8")
gm.auto_commit(str(a), label="NiCo: test 2")
check("selbst gesetztes Profil bleibt",
      subprocess.run(["git", "config", "user.email"], cwd=a, capture_output=True, text=True).stdout.strip()
      == "eigen@example.org")
check("NiCo-Commit trotzdem mit Herkunft", git("log", "-1", "--format=%ae", cwd=a) == want)

print("2. Erzwungen hochladen mit --force-with-lease")
check("stale info wird REMOTE_CHANGED",
      gm.classify_push_error(" ! [rejected]        main -> main (stale info)") == "REMOTE_CHANGED")
check("normale Ablehnung bleibt NOT_FAST_FORWARD",
      gm.classify_push_error(" ! [rejected] main -> main (non-fast-forward)") == "NOT_FAST_FORWARD")
git("fetch", "-q", cwd=a)                       # what the start guard saw
(b / "laptop.nix").write_text("{ }\n", encoding="utf-8")
git("add", "-A", cwd=b)
git("commit", "-qm", "vom Laptop", cwd=b)
git("push", "-q", cwd=b)                        # arrives after the guard looked
laptop_head = git("rev-parse", "HEAD", cwd=b)
ok, out, code = gm.git_push_force(str(a))
check("abgelehnt mit REMOTE_CHANGED", not ok and code == "REMOTE_CHANGED", (ok, code, out[-200:]))
check("Commit des Laptops ist noch auf dem Remote",
      git("rev-parse", "main", cwd=remote) == laptop_head)
git("fetch", "-q", cwd=a)                       # the guard looks again
ok, out, code = gm.git_push_force(str(a))
check("nach erneutem Holen: überschrieben wie gewollt", ok, (code, out[-200:]))
check("Remote trägt jetzt den Stand des Desktops",
      git("rev-parse", "main", cwd=remote) == git("rev-parse", "HEAD", cwd=a))

print("4./5. Texte")
ui = (ROOT / "nico" / "static" / "js" / "ui.js").read_text(encoding="utf-8")
check("ui.js kennt REMOTE_CHANGED", "REMOTE_CHANGED:" in ui)
for p in sorted((ROOT / "nico" / "static" / "lang").glob("*.json")):
    d = json.loads(p.read_text(encoding="utf-8"))
    ok = (d.get("git.pushErr.REMOTE_CHANGED")
          and "reflog" in d.get("git.large.backupNote", "").lower()
          and "passwd" in d.get("field.userPassHint", ""))
    check(f"{p.stem}: drei Texte", bool(ok))

print()
if fails:
    print("FEHLGESCHLAGEN:", fails)
    sys.exit(1)
print("ALLE PRÜFUNGEN BESTANDEN")
