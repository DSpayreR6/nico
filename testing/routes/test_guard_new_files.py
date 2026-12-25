"""Test: Startdialog „lokal geändert“ – keine Schleife durch neue Dateien.

Gemeldet von Martin (2026-12-24, Raspi-Config als fremde Config): Der
Startdialog kam nach jedem „Jetzt verwerfen“ wieder. Ursache: `.gitignore`
(Hygiene-Dialog) und `config.json` (Fremddatei-Dialog „behalten“) waren neu
angelegt und nie in einen Sicherungspunkt gekommen. Der Startdialog zählt
neue Config-Dateien als Änderung, „verwerfen“ (`git reset --hard HEAD`)
entfernt aber keine neue Datei.

Geprüft:
  1. die Lage selbst: nur neue Dateien → `dirty_tracked` False; verwerfen
     ändert daran nichts (der alte Fehler), der Sicherungspunkt beendet sie
  2. gemischte Lage: geänderte Datei + neue Datei → `dirty_tracked` True
  3. die Dialoge, die die Dateien anlegen, nehmen sie gleich auf
  4. andere vorgemerkte Dateien bleiben vorgemerkt, nicht mit aufgenommen
  5. die Oberfläche: Karte „Sicherungspunkt“, „verwerfen“ nur bei Bedarf
  6. dasselbe für eine schon versionierte config.json, die ein Dialog
     ändert (Martin, 2026-12-25: Fremddateien behalten → git_keep_files
     in config.json, nicht committet → Startdialog „lokal geändert“)

Läuft ohne Server-Prozess und ohne Browser, legt eigene Wegwerf-Repos an.
"""
import json, os, pathlib, re, subprocess, sys, tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

fails = []
def check(label, cond, got=None):
    print(("  OK   " if cond else "  FAIL ") + label + ("" if cond or got is None else f"  (war: {got})"))
    if not cond: fails.append(label)


def git(d, *args):
    return subprocess.run(["git"] + list(args), cwd=d, capture_output=True, text=True).stdout


def make_env():
    """Config mit Repo, lokalem Remote und Upstream; gibt (client, dir, hdr)."""
    tmp = pathlib.Path(tempfile.mkdtemp())
    cfg_home = tmp / "xdg"
    (cfg_home / "nico").mkdir(parents=True)
    os.environ["XDG_CONFIG_HOME"] = str(cfg_home)
    os.environ["XDG_CACHE_HOME"] = str(tmp / "cache")
    d = tmp / "config"
    d.mkdir()
    (cfg_home / "nico" / "settings.json").write_text(
        json.dumps({"nixos_config_dir": str(d), "language": "de"}), encoding="utf-8")
    from nico import config_manager
    config_manager.APP_SETTINGS_FILE = cfg_home / "nico" / "settings.json"

    from nico import generator
    (d / "configuration.nix").write_text(
        generator.generate_configuration_nix({"hostname": "pi", "username": "nico"}),
        encoding="utf-8")
    bare = tmp / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", str(bare)], capture_output=True)
    for args in (["init", "-q", "-b", "main"], ["config", "user.email", "t@t"],
                 ["config", "user.name", "t"], ["add", "configuration.nix"],
                 ["commit", "-q", "-m", "init"], ["remote", "add", "origin", str(bare)],
                 ["push", "-q", "-u", "origin", "main"]):
        subprocess.run(["git"] + args, cwd=d, capture_output=True)

    from nico.server import create_app
    c = create_app().test_client()
    csrf = re.search(r'name="csrf-token" content="([^"]+)"',
                     c.get("/").get_data(as_text=True)).group(1)
    c.environ_base["HTTP_X_CSRF_TOKEN"] = csrf
    return c, d, {"X-CSRF-Token": csrf}


from nico import git_manager

print("1. Nur neue Dateien: verwerfen hilft nicht, der Sicherungspunkt schon")
c, d, hdr = make_env()
(d / "config.json").write_text('{"git_keep_files": ["STAND.txt"]}', encoding="utf-8")
(d / ".gitignore").write_text("# NiCo\nresult\n", encoding="utf-8")
st = git_manager.check_start_guard(str(d))
check("Lage = dirty", st.get("state") == "dirty", st.get("state"))
check("dirty_tracked = False", st.get("dirty_tracked") is False, st.get("dirty_tracked"))
r = c.post("/api/git/discard-local", headers=hdr).get_json()
check("verwerfen meldet Erfolg", r.get("success") is True, r)
st = git_manager.check_start_guard(str(d))
check("…und die Lage ist danach unverändert dirty (deshalb die Schleife)",
      st.get("state") == "dirty", st.get("state"))
r = c.post("/api/git/commit", headers=hdr).get_json()
check("Sicherungspunkt gelingt", r.get("success") is True, r)
st = git_manager.check_start_guard(str(d))
check("danach nicht mehr dirty", st.get("state") == "ahead", st.get("state"))
check("beide Dateien versioniert",
      set(git(d, "ls-files").split()) >= {"config.json", ".gitignore"}, git(d, "ls-files"))

print("2. Geänderte und neue Datei: verwerfen bleibt angeboten")
c, d, hdr = make_env()
with open(d / "configuration.nix", "a", encoding="utf-8") as f:
    f.write("\n# edited\n")
(d / "config.json").write_text("{}", encoding="utf-8")
st = git_manager.check_start_guard(str(d))
check("dirty_tracked = True", st.get("dirty_tracked") is True, st.get("dirty_tracked"))

print("3. Die Dialoge nehmen neue Dateien gleich auf")
c, d, hdr = make_env()
r = c.post("/api/git/hygiene/fix", json={"actions": ["gitignore"]}, headers=hdr).get_json()
check("Hygiene: .gitignore ergänzt", r.get("success") is True, r)
check("Hygiene: .gitignore versioniert", ".gitignore" in git(d, "ls-files").split(),
      git(d, "ls-files"))
r = c.patch("/api/config/settings", json={"push_after_save": False}, headers=hdr)
check("Einstellung gespeichert", r.status_code == 200, r.status_code)
check("Einstellung: config.json versioniert", "config.json" in git(d, "ls-files").split(),
      git(d, "ls-files"))
st = git_manager.check_start_guard(str(d))
check("Startdialog meldet keine Änderung", st.get("state") == "ahead", st.get("state"))

print("4. Schon Vorgemerktes bleibt vorgemerkt")
c, d, hdr = make_env()
(d / "extra.nix").write_text("{ }\n", encoding="utf-8")
git(d, "add", "extra.nix")
git_manager.remember_index(str(d))
(d / "config.json").write_text("{}", encoding="utf-8")
ok, msg = git_manager.commit_nico_files(str(d))
check("Aufnahme gelingt", ok, msg)
check("config.json im Sicherungspunkt",
      "config.json" in git(d, "show", "--name-only", "--format=", "HEAD").split())
check("extra.nix nicht im Sicherungspunkt",
      "extra.nix" not in git(d, "show", "--name-only", "--format=", "HEAD").split())
check("extra.nix weiter vorgemerkt",
      "extra.nix" in git(d, "diff", "--cached", "--name-only").split())
check("kein Fehlalarm „von außen vorgemerkt“", not git_manager.index_marked_outside(str(d)))
# A selection outside NiCo: a file marked in a terminal after NiCo's last
# staging. (`git add -N` would not do: write-tree leaves intent-to-add out,
# index_marked_outside cannot see it - the old check passed only because
# commit_new_nico_files stopped before the question.)
(d / "other.nix").write_text("{ }\n", encoding="utf-8")
git(d, "add", "other.nix")
(d / "config.json").write_text('{"x": 1}', encoding="utf-8")
before = git(d, "rev-parse", "HEAD")
git_manager.commit_nico_files(str(d))
check("fremde Vormerkung: kein Sicherungspunkt", git(d, "rev-parse", "HEAD") == before)

print("5. Oberfläche")
js = (ROOT / "nico/static/js/git.js").read_text(encoding="utf-8")
check("Karte „Sicherungspunkt“ vorhanden", 'data-card="commit"' in js)
check("„verwerfen“ nur, wenn es etwas rückgängig machen kann",
      "check.dirty_tracked === false" in js)
check("Karte ruft /api/git/commit", "'/api/git/commit'" in js)

print("6. Geänderte, schon versionierte config.json")
c, d, hdr = make_env()
(d / "config.json").write_text('{"hosts_dir": "hosts"}', encoding="utf-8")
(d / "tool.py").write_text("print(1)\n", encoding="utf-8")
git(d, "add", "config.json", "tool.py"); git(d, "commit", "-q", "-m", "fremd")
git(d, "push", "-q")
git_manager.remember_index(str(d))
r = c.post("/api/git/foreign-cleanup", json={"keep": ["tool.py"]}, headers=hdr).get_json()
check("Aufräumen „behalten“ gelingt", r.get("success") is True, r)
keep = json.loads((d / "config.json").read_text(encoding="utf-8")).get("git_keep_files")
check("tool.py in git_keep_files gemerkt", keep == ["tool.py"], keep)
check("config.json ohne offene Änderung",
      git(d, "status", "--porcelain", "--", "config.json").strip() == "",
      git(d, "status", "--porcelain"))
check("Sicherungspunkt nennt die Änderung",
      "config.json updated" in git(d, "log", "-1", "--format=%s"), git(d, "log", "-1", "--format=%s"))
st = git_manager.check_start_guard(str(d))
check("Startdialog meldet keine Änderung", st.get("state") == "ahead", st.get("state"))
r = c.patch("/api/config/settings", json={"push_after_save": True}, headers=hdr)
check("Einstellung geändert", r.status_code == 200, r.status_code)
check("Einstellung: config.json ohne offene Änderung",
      git(d, "status", "--porcelain", "--", "config.json").strip() == "",
      git(d, "status", "--porcelain"))

print()
if fails:
    print(f"FEHLGESCHLAGEN: {len(fails)}")
    sys.exit(1)
print("Alle Prüfungen bestanden.")
