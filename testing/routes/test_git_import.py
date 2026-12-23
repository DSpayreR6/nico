#!/usr/bin/env python3
"""Config aus einem Git-Repository holen (Martin, 2026-12-21/23).

Auf einem neuen Rechner war das bisher nur mit `git clone` von Hand möglich;
der Weg „ZIP + Remote einrichten“ endete in zwei getrennten Verläufen
(master gegen main), VM 2026-12-22. Der neue Importweg klont erst in
`.nico-clone` im Config-Verzeichnis, prüft dort und tauscht erst dann.

Geprüft wird:
  1. Verbindungsprüfung: nicht erreichbar → Klasse, nichts geändert.
  2. Erster Start (nur .git, .gitignore, Hardware-Datei): keine Frage,
     geklont mit Remote und Branch, Sicherung still mit Verlauf.
  3. Vorhandene Config: erst Frage, ohne Bestätigung unverändert; mit
     Bestätigung ersetzt, ZIP enthält alte Config und alten Verlauf.
  4. Repository ohne configuration.nix/flake.nix: abgelehnt, unverändert.
  5. Datei, die Nix nicht lesen kann: genannt, unverändert; mit
     „Trotzdem übernehmen“ geholt.
  6. Klonen scheitert: Klasse gemeldet, unverändert, kein Rest.
  7. Adresse mit führendem Strich: abgelehnt.
  8. Hardware-Dialog: „Neuer Host …“ nur bei einer flake.nix von NiCo.

Lauf: nix-shell shell.nix --run "python testing/routes/test_git_import.py"
"""
import json, os, re, subprocess, sys, tempfile, zipfile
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

from nico import git_manager, server  # noqa: E402
from nico.routes.hardware import decision_json, _can_add_host  # noqa: E402

fails = []
def check(label, cond, got=None):
    print(("  OK   " if cond else "  FAIL ") + label + ("" if cond or got is None else f"  (war: {got})"))
    if not cond: fails.append(label)

ENV = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
       "GIT_COMMITTER_EMAIL": "t@t", "LC_ALL": "C"}
def git(*args, cwd):
    r = subprocess.run(["git", *args], cwd=cwd, env=ENV, capture_output=True, text=True)
    return r.returncode, (r.stdout + r.stderr).strip()

def bare_repo(files: dict[str, str]):
    """A bare repository with one commit on `main`, as on GitHub."""
    bare = Path(tempfile.mkdtemp(prefix="nico-bare-"))
    git("init", "-q", "--bare", "-b", "main", str(bare), cwd=bare)
    seed = Path(tempfile.mkdtemp(prefix="nico-seed-"))
    git("init", "-q", "-b", "main", cwd=seed)
    for rel, text in files.items():
        (seed / rel).parent.mkdir(parents=True, exist_ok=True)
        (seed / rel).write_text(text)
    git("add", ".", cwd=seed); git("commit", "-q", "-m", "start", cwd=seed)
    git("push", "-q", str(bare), "main", cwd=seed)
    return bare

def snapshot(d: Path) -> dict:
    return {p.relative_to(d).as_posix(): p.read_bytes()
            for p in sorted(d.rglob("*")) if p.is_file()}

def reset_cfg(files: dict[str, str]):
    """Fresh config dir as the first start leaves it, plus `files`."""
    global cfg
    import shutil
    shutil.rmtree(cfg, ignore_errors=True)
    cfg.mkdir()
    for rel, text in files.items():
        (cfg / rel).parent.mkdir(parents=True, exist_ok=True)
        (cfg / rel).write_text(text)
    git_manager.init_repo(str(cfg))

client = server.create_app().test_client()
page = client.get("/").get_data(as_text=True)
csrf = re.search(r'<meta name="csrf-token" content="([^"]+)"', page).group(1)
H = {"X-CSRF-Token": csrf, "Content-Type": "application/json"}
def post(url, body):
    r = client.post(url, headers=H, data=json.dumps(body))
    return r.status_code, (r.get_json(silent=True) or {})

good = bare_repo({"configuration.nix": "{ ... }: { networking.hostName = \"nix-vm\"; }\n",
                  "hosts/nix-vm/default.nix": "{ ... }: { }\n"})

print("1. Verbindungsprüfung")
reset_cfg({})
s, r = post("/api/import/git/check", {"url": str(good) + "-gibtsnicht"})
check("nicht erreichbar: ok false, mit Klasse", r.get("ok") is False and r.get("error_code"), r)
s, r = post("/api/import/git/check", {"url": str(good)})
check("erreichbar: ok", r.get("ok") is True, r)

print("\n2. Erster Start")
reset_cfg({"hardware-configuration.nix": "{ ... }: { }\n"})
(cfg / "config.json").write_text("{}", encoding="utf-8")
s, r = post("/api/import/git/check", {"url": str(good)})
check("keine Frage beim ersten Start", r.get("needs_backup") is False, r)
s, r = post("/api/import/git/apply", {"url": str(good)})
check("geholt", r.get("success") is True, r)
check("Dateien da", (cfg / "configuration.nix").is_file()
      and (cfg / "hosts/nix-vm/default.nix").is_file())
check("Remote origin = Repository", git("remote", "get-url", "origin", cwd=cfg)[1] == str(good))
check("Branch main folgt origin/main",
      git("rev-parse", "--abbrev-ref", "main@{u}", cwd=cfg)[1] == "origin/main")
check("kein .nico-clone übrig", not (cfg / ".nico-clone").exists())
z = r.get("zip_name") or ""
check("still gesichert", z and (cfg / z).is_file(), r)
if z and (cfg / z).is_file():
    names = zipfile.ZipFile(cfg / z).namelist()
    check("Sicherung enthält Hardware-Datei und Verlauf",
          "hardware-configuration.nix" in names and ".git/HEAD" in names, names[:8])
check("Hardware-Antwort dabei", isinstance(r.get("hardware"), dict), r)

print("\n3. Vorhandene Config")
reset_cfg({"configuration.nix": "{ ... }: { networking.hostName = \"alt\"; }\n"})
old_head = git("rev-parse", "HEAD", cwd=cfg)[1]
s, r = post("/api/import/git/check", {"url": str(good)})
check("Frage angekündigt", r.get("needs_backup") is True, r)
before = snapshot(cfg)
s, r = post("/api/import/git/apply", {"url": str(good)})
check("ohne Bestätigung: Frage", r.get("needs_backup_confirmation") is True, r)
check("ohne Bestätigung: unverändert", snapshot(cfg) == before)
s, r = post("/api/import/git/apply", {"url": str(good), "confirmed": True})
check("mit Bestätigung: geholt", r.get("success") is True, r)
check("neue Config", "nix-vm" in (cfg / "configuration.nix").read_text())
z = r.get("zip_name") or ""
if z and (cfg / z).is_file():
    zf = zipfile.ZipFile(cfg / z)
    check("ZIP: alte configuration.nix", b"alt" in zf.read("configuration.nix"))
    check("ZIP: alter Verlauf", any(n.startswith(".git/") for n in zf.namelist()))
else:
    check("ZIP angelegt", False, r)
check("Verlauf ist jetzt der des Repositorys",
      git("rev-parse", "HEAD", cwd=cfg)[1] != old_head
      and git("rev-parse", "HEAD", cwd=cfg)[1] == git("rev-parse", "main", cwd=good)[1])

print("\n4. Repository ohne Config")
reset_cfg({"configuration.nix": "{ ... }: { }\n"})
before = snapshot(cfg)
empty = bare_repo({"README.md": "hallo\n"})
s, r = post("/api/import/git/apply", {"url": str(empty), "confirmed": True})
check("abgelehnt", r.get("error") == "ERR_CLONE_NO_CONFIG", r)
check("unverändert, kein Rest", snapshot(cfg) == before and not (cfg / ".nico-clone").exists())

print("\n5. Datei, die Nix nicht lesen kann")
broken = bare_repo({"configuration.nix": "{ ... }: { }\n", "modules/kaputt.nix": "{ a = ; }\n"})
s, r = post("/api/import/git/apply", {"url": str(broken), "confirmed": True})
files = [f.get("file") for f in r.get("files", [])]
check("genannt", r.get("needs_parse_confirmation") is True and "modules/kaputt.nix" in files, r)
check("unverändert, kein Rest", snapshot(cfg) == before and not (cfg / ".nico-clone").exists())
s, r = post("/api/import/git/apply", {"url": str(broken), "confirmed": True, "accept_parse": True})
check("„Trotzdem übernehmen“: geholt", r.get("success") is True
      and (cfg / "modules/kaputt.nix").is_file(), r)

print("\n6. Klonen scheitert")
reset_cfg({"configuration.nix": "{ ... }: { }\n"})
before = snapshot(cfg)
s, r = post("/api/import/git/apply", {"url": str(good) + "-gibtsnicht", "confirmed": True})
check("Fehler mit Klasse", r.get("error") == "ERR_CLONE_FAILED" and r.get("error_code"), r)
check("unverändert, kein Rest", snapshot(cfg) == before and not (cfg / ".nico-clone").exists())

print("\n7. Adresse mit Strich")
s, r = post("/api/import/git/check", {"url": "--upload-pack=touch /tmp/x"})
check("check: abgelehnt", s == 400 and r.get("error") == "ERR_INVALID_URL", r)
s, r = post("/api/import/git/apply", {"url": "--upload-pack=touch /tmp/x", "confirmed": True})
check("apply: abgelehnt", s == 400 and r.get("error") == "ERR_INVALID_URL", r)

print("\n8. „Neuer Host …“ im Hardware-Dialog")
check("ohne flake.nix: nein", _can_add_host(cfg) is False)
(cfg / "flake.nix").write_text("{ outputs = { self }: { }; }\n")
check("fremde flake.nix: nein", _can_add_host(cfg) is False)
from nico import generator  # noqa: E402
(cfg / "flake.nix").write_text(generator.generate_flake_nix(
    {"flake_hosts": [{"name": "nix-vm"}]}, nixos_dir=str(cfg)))
check("flake.nix von NiCo: ja", _can_add_host(cfg) is True)
check("steht in der Hardware-Antwort", "can_add_host" in decision_json(str(cfg))
      or decision_json(str(cfg)).get("allowed") is False)

print()
if fails:
    print(f"FEHLGESCHLAGEN: {len(fails)}")
    for f in fails:
        print("  -", f)
    sys.exit(1)
print("Alle Prüfungen bestanden.")
