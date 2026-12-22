#!/usr/bin/env python3
"""Remote einrichten: prüfen, verständlich scheitern, Branch-Namen (Martin,
VM 2026-12-22).

In der VM ging dreimal etwas schief, und NiCo sagte jedes Mal etwas anderes
als die Ursache:
  - eine E-Mail-Adresse statt des GitHub-Namens in der Adresse – NiCo nahm
    sie an, später kam nur „Remote-Branch noch nicht zugeordnet“;
  - GitHub hängt an „not a valid repository name“ und „Repository not
    found“ dieselbe Zeile wie an einen fehlenden Schlüssel – beides las sich
    als „SSH-Schlüssel fehlt“;
  - eine Config aus einer ZIP-Sicherung lag auf `master`, verbunden mit
    `origin/main`: holen ging, hochladen nicht (git verweigert bei
    unterschiedlichen Namen und schlägt `git push origin HEAD` vor, das einen
    zweiten Branch anlegt).

Geprüft wird:
  1. Fehlerklassen: falscher Name, nicht gefunden, Schlüssel.
  2. test_remote_url liest ein erreichbares Repository, meldet ein fehlendes.
  3. Route set-remote: prüft vorher, speichert bei Fehler nichts; `force`
     speichert trotzdem.
  4. Hochladen mit lokalem `master` und Remote-`main` gelingt und legt
     keinen zweiten Branch an.
  5. Verbinden mit Umbenennen: master → main; ohne den Wunsch bleibt der
     Name; ein schon vorhandener lokaler Branch wird nicht überschrieben.

Lauf: nix-shell shell.nix --run "python testing/routes/test_remote_check.py"
"""
import json, os, re, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

xdg = Path(tempfile.mkdtemp(prefix="nico-xdg-"))
os.environ["XDG_CONFIG_HOME"] = str(xdg)
cfg = Path(tempfile.mkdtemp(prefix="nico-cfg-"))
(cfg / "config.json").write_text("{}", encoding="utf-8")
(xdg / "nico").mkdir(parents=True)
(xdg / "nico" / "settings.json").write_text(
    json.dumps({"nixos_config_dir": str(cfg), "language": "de", "git_sync": False}),
    encoding="utf-8")

from nico import git_manager, server  # noqa: E402

fails = []
def check(label, cond, got=None):
    print(("  OK   " if cond else "  FAIL ") + label + ("" if cond or got is None else f"  (war: {got})"))
    if not cond: fails.append(label)

ENV = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
       "GIT_COMMITTER_EMAIL": "t@t", "LC_ALL": "C"}
def git(*args, cwd):
    r = subprocess.run(["git", *args], cwd=cwd, env=ENV, capture_output=True, text=True)
    return r.returncode, (r.stdout + r.stderr).strip()

def remote_with_main():
    """A bare repository with one commit on `main`, as on GitHub."""
    bare = Path(tempfile.mkdtemp(prefix="nico-bare-"))
    git("init", "-q", "--bare", "-b", "main", str(bare), cwd=bare)
    seed = Path(tempfile.mkdtemp(prefix="nico-seed-"))
    git("init", "-q", "-b", "main", cwd=seed)
    (seed / "configuration.nix").write_text("{ }\n")
    git("add", ".", cwd=seed); git("commit", "-q", "-m", "start", cwd=seed)
    git("push", "-q", str(bare), "main", cwd=seed)
    return bare

print("1. Fehlerklassen")
C = git_manager.classify_push_error
check("E-Mail statt Name → BAD_REPO_NAME", C(
    "ERROR: dspayre.ms@gmail.com/x is not a valid repository name\n"
    "fatal: Could not read from remote repository.") == "BAD_REPO_NAME")
check("nicht gefunden → NOT_FOUND", C(
    "ERROR: Repository not found.\nfatal: Could not read from remote repository.") == "NOT_FOUND")
check("Schlüssel → NO_KEY", C(
    "git@github.com: Permission denied (publickey).\n"
    "fatal: Could not read from remote repository.") == "NO_KEY")

print("\n2. test_remote_url")
bare = remote_with_main()
ok, code, _ = git_manager.test_remote_url(str(cfg), str(bare))
check("erreichbares Repository: ok", ok, code)
ok, code, _ = git_manager.test_remote_url(str(cfg), str(bare) + "-gibtsnicht")
check("fehlendes Repository: nicht ok", not ok, code)

print("\n3. Route set-remote")
git("init", "-q", "-b", "master", cwd=cfg)
(cfg / "configuration.nix").write_text("{ }\n")
git("add", ".", cwd=cfg); git("commit", "-q", "-m", "zip", cwd=cfg)
client = server.create_app().test_client()
page = client.get("/").get_data(as_text=True)
csrf = re.search(r'<meta name="csrf-token" content="([^"]+)"', page).group(1)
H = {"X-CSRF-Token": csrf, "Content-Type": "application/json"}
def post(url, body):
    r = client.post(url, headers=H, data=json.dumps(body))
    return r.status_code, (r.get_json(silent=True) or {})

s, r = post("/api/git/set-remote", {"url": str(bare) + "-gibtsnicht"})
check("Fehler gemeldet, mit Klasse", r.get("check_failed") and r.get("error_code"), r)
check("nichts gespeichert", git("remote", cwd=cfg)[1] == "")
s, r = post("/api/git/set-remote", {"url": str(bare) + "-gibtsnicht", "force": True})
check("„Trotzdem speichern“ speichert", r.get("success") and git("remote", cwd=cfg)[1] == "origin", r)
s, r = post("/api/git/set-remote", {"url": str(bare)})
check("erreichbar: gespeichert", r.get("success")
      and git("remote", "get-url", "origin", cwd=cfg)[1] == str(bare), r)

print("\n4. Hochladen mit master → origin/main")
# The VM case: the remote's history, a local branch of another name.
git("fetch", "-q", "origin", cwd=cfg)
git("reset", "-q", "--hard", "origin/main", cwd=cfg)
git("branch", "--set-upstream-to", "origin/main", "master", cwd=cfg)
(cfg / "hardware-configuration.nix").write_text("{ }\n")
git("add", ".", cwd=cfg); git("commit", "-q", "-m", "hw", cwd=cfg)
ok, msg, code = git_manager.git_push(str(cfg))
check("Hochladen gelingt", ok, (msg, code))
heads = git("ls-remote", "--heads", str(bare), cwd=cfg)[1]
check("auf dem Remote nur main, kein zweiter Branch",
      "refs/heads/main" in heads and "refs/heads/master" not in heads, heads)
check("main auf dem Remote hat den neuen Sicherungspunkt",
      git("rev-parse", "HEAD", cwd=cfg)[1] in heads, heads)
ok, code, _ = git_manager.check_write_access(str(cfg))
check("Schreibprüfung (dry run) auch", ok, code)

print("\n5. Verbinden mit Umbenennen")
s, r = post("/api/git/set-upstream", {"branch": "origin/main"})
check("ohne Wunsch: Name bleibt master", r.get("success")
      and git("rev-parse", "--abbrev-ref", "HEAD", cwd=cfg)[1] == "master", r)
s, r = post("/api/git/set-upstream", {"branch": "origin/main", "rename": True})
check("mit Wunsch: heißt jetzt main", r.get("success")
      and git("rev-parse", "--abbrev-ref", "HEAD", cwd=cfg)[1] == "main", r)
check("main folgt origin/main",
      git("rev-parse", "--abbrev-ref", "main@{u}", cwd=cfg)[1] == "origin/main")
git("checkout", "-q", "-b", "master", cwd=cfg)        # main exists locally now
s, r = post("/api/git/set-upstream", {"branch": "origin/main", "rename": True})
check("lokales main vorhanden: kein Überschreiben, verbunden",
      r.get("success") and git("rev-parse", "--abbrev-ref", "HEAD", cwd=cfg)[1] == "master", r)

print()
if fails:
    print(f"FEHLGESCHLAGEN: {len(fails)}")
    sys.exit(1)
print("Alle Prüfungen bestanden.")
