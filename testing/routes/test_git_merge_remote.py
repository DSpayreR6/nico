"""Test: Zusammenführen, wenn lokaler und Remote-Stand auseinanderlaufen.

Gemeldet von Martin (2026-12-26): Eine zweite Maschine (nix-milet) hatte
hochgeladen, der Desktop legte nach dem Rebuild einen Sicherungspunkt an –
das Hochladen wurde abgelehnt, „Holen“ scheiterte (`git pull` ohne
Strategie bricht bei auseinanderlaufenden Ständen ab), und der Startdialog
bot nur „lokal verwerfen“ oder „Remote überschreiben“. Beide hatten
verschiedene Dateien geändert, nichts stand im Weg.

Geprüft, mit echtem Remote und zwei Klonen (zwei Rechner):
  1. verschiedene Dateien: Startdialog meldet can_merge; Zusammenführen und
     Hochladen bringt beide Seiten zusammen, die Historie bleibt eine Linie
  2. dieselbe Datei auf beiden Seiten: can_merge False mit Dateiname,
     Zusammenführen lehnt ab und ändert nichts
  3. „Holen“ bei auseinanderlaufenden Ständen klappt jetzt, bei nur
     neuem Remote als Vorspulen
  4. ungesicherte Änderungen: ohne commit abgelehnt, mit commit erst
     Sicherungspunkt, dann zusammengeführt
  5. ein Rebase, der doch scheitert (unversionierte Datei im Weg), wird
     abgebrochen – alles wie vorher
  6. Oberfläche: Karte im Startdialog, Knopf am abgelehnten Hochladen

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
    return subprocess.run(["git"] + list(args), cwd=d, capture_output=True, text=True).stdout.strip()


tmp = pathlib.Path(tempfile.mkdtemp())
cfg_home = tmp / "xdg"
(cfg_home / "nico").mkdir(parents=True)
os.environ["XDG_CONFIG_HOME"] = str(cfg_home)
os.environ["XDG_CACHE_HOME"] = str(tmp / "cache")
os.environ["GIT_AUTHOR_NAME"] = os.environ["GIT_COMMITTER_NAME"] = "t"
os.environ["GIT_AUTHOR_EMAIL"] = os.environ["GIT_COMMITTER_EMAIL"] = "t@t"
d = tmp / "desktop"
d.mkdir()
(cfg_home / "nico" / "settings.json").write_text(
    json.dumps({"nixos_config_dir": str(d), "language": "de"}), encoding="utf-8")
from nico import config_manager  # noqa: E402
config_manager.APP_SETTINGS_FILE = cfg_home / "nico" / "settings.json"
from nico import generator  # noqa: E402
(d / "configuration.nix").write_text(
    generator.generate_configuration_nix({"hostname": "pi", "username": "nico"}), encoding="utf-8")
(d / "hosts").mkdir()
(d / "hosts" / "milet.nix").write_text("{ ... }: {\n}\n", encoding="utf-8")
bare = tmp / "remote.git"
subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], capture_output=True)
for args in (["init", "-q", "-b", "main"], ["config", "user.email", "t@t"],
             ["config", "user.name", "t"], ["add", "-A"],
             ["commit", "-q", "-m", "init"], ["remote", "add", "origin", str(bare)],
             ["push", "-q", "-u", "origin", "main"]):
    subprocess.run(["git"] + args, cwd=d, capture_output=True)
other = tmp / "milet"
subprocess.run(["git", "clone", "-q", str(bare), str(other)], capture_output=True)

from nico.server import create_app  # noqa: E402
c = create_app().test_client()
csrf = re.search(r'name="csrf-token" content="([^"]+)"', c.get("/").get_data(as_text=True)).group(1)
c.environ_base["HTTP_X_CSRF_TOKEN"] = csrf


def other_commit(path, text, msg):
    p = other / path
    git(other, "pull", "-q", "--rebase")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    git(other, "add", "-A"); git(other, "commit", "-q", "-m", msg); git(other, "push", "-q")


def local_commit(path, text, msg):
    (d / path).write_text(text, encoding="utf-8")
    git(d, "add", "-A"); git(d, "commit", "-q", "-m", msg)


def edit_co(text):
    co = d / "configuration.nix"
    co.write_text(co.read_text(encoding="utf-8") + text, encoding="utf-8")


print("1. Verschiedene Dateien")
other_commit("hosts/milet.nix", "{ ... }: {\n  # milet\n}\n", "milet: thales")
co_text = (d / "configuration.nix").read_text(encoding="utf-8") + "# desktop\n"
local_commit("configuration.nix", co_text, "NiCo: rebuild succeeded")
r = c.post("/api/git/push").get_json()
check("Hochladen abgelehnt: NOT_FAST_FORWARD", r.get("error_code") == "NOT_FAST_FORWARD", r)
st = c.get("/api/git/start-check").get_json()
check("Startdialog: auseinander", st["state"] == "diverged", st["state"])
check("… zusammenführbar", st.get("can_merge") is True and st.get("merge_overlap") == [], st.get("merge_overlap"))
r = c.post("/api/git/merge-remote", json={"push": True}).get_json()
check("Zusammenführen und hochladen", r.get("success"), r)
check("… was hereinkam", any(x.get("message") == "milet: thales" for x in r["info"].get("commits", [])), r["info"])
check("lokal: beide Änderungen", "# milet" in (d / "hosts/milet.nix").read_text()
      and "# desktop" in (d / "configuration.nix").read_text())
check("Remote = lokal", git(d, "rev-parse", "HEAD") == git(bare, "rev-parse", "main"))
check("Historie eine Linie (kein Merge-Commit)", git(d, "rev-list", "--merges", "HEAD") == "")
st = c.get("/api/git/start-check").get_json()
check("danach: alles gleich", st["state"] == "clean_up_to_date", st["state"])

print("\n2. Dieselbe Datei auf beiden Seiten")
other_commit("configuration.nix", co_text + "# milet too\n", "milet: co")
head_before = git(d, "rev-parse", "HEAD")
local_commit("configuration.nix", co_text + "# desktop again\n", "NiCo: local")
head_before = git(d, "rev-parse", "HEAD")
st = c.get("/api/git/start-check").get_json()
check("nicht zusammenführbar, mit Datei", st.get("can_merge") is False
      and st.get("merge_overlap") == ["configuration.nix"], st.get("merge_overlap"))
r = c.post("/api/git/merge-remote", json={"push": True}).get_json()
check("abgelehnt: ERR_GIT_MERGE_OVERLAP mit Datei",
      not r["success"] and r["message"].startswith("ERR_GIT_MERGE_OVERLAP") and "configuration.nix" in r["message"], r)
check("nichts verändert", git(d, "rev-parse", "HEAD") == head_before and git(d, "status", "--porcelain") == "")
r = c.post("/api/git/pull").get_json()
check("Holen: ebenso abgelehnt, nichts verändert", not r["success"]
      and r["message"].startswith("ERR_GIT_MERGE_OVERLAP") and git(d, "rev-parse", "HEAD") == head_before, r)
# back to a common state for the next parts
git(d, "reset", "-q", "--hard", "origin/main")

print("\n3. Holen")
other_commit("hosts/milet.nix", "{ ... }: {\n  # milet 2\n}\n", "milet: 2")
r = c.post("/api/git/pull").get_json()
check("nur Remote neu: vorgespult", r["success"] and "# milet 2" in (d / "hosts/milet.nix").read_text(), r)
other_commit("hosts/milet.nix", "{ ... }: {\n  # milet 3\n}\n", "milet: 3")
edit_co("# local 3\n"); git(d, "commit", "-qam", "NiCo: local 3")
r = c.post("/api/git/pull").get_json()
check("auseinander: Holen klappt jetzt", r["success"] and "# milet 3" in (d / "hosts/milet.nix").read_text()
      and "# local 3" in (d / "configuration.nix").read_text(), r)
check("… lokaler Sicherungspunkt obenauf", git(d, "log", "-1", "--format=%s") == "NiCo: local 3")
git(d, "push", "-q")

print("\n4. Ungesicherte Änderungen")
other_commit("hosts/milet.nix", "{ ... }: {\n  # milet 4\n}\n", "milet: 4")
edit_co("# local 4\n"); git(d, "commit", "-qam", "NiCo: local 4")
edit_co("# unsaved\n")
git(d, "fetch", "-q")
r = c.post("/api/git/merge-remote", json={}).get_json()
check("ohne commit: ERR_GIT_MERGE_DIRTY", r["message"] == "ERR_GIT_MERGE_DIRTY", r)
st = c.get("/api/git/start-check").get_json()
check("Startdialog: zusammenführbar trotz Änderung (wird Sicherungspunkt)", st.get("can_merge") is True, st)
r = c.post("/api/git/merge-remote", json={"commit": True}).get_json()
check("mit commit: zusammengeführt", r["success"] and "# unsaved" in (d / "configuration.nix").read_text()
      and "# milet 4" in (d / "hosts/milet.nix").read_text(), r)
check("… nichts mehr offen", git(d, "status", "--porcelain") == "")
git(d, "push", "-q")

print("\n5. Rebase scheitert doch")
other_commit("modules/new.nix", "{ ... }: { }\n", "milet: new module")
edit_co("# local 5\n"); git(d, "commit", "-qam", "NiCo: local 5")
(d / "modules").mkdir(exist_ok=True)
(d / "modules" / "new.nix").write_text("# mine, untracked\n", encoding="utf-8")
head_before = git(d, "rev-parse", "HEAD")
r = c.post("/api/git/merge-remote", json={}).get_json()
check("abgebrochen: ERR_GIT_MERGE_FAILED", not r["success"] and r["message"].startswith("ERR_GIT_MERGE_FAILED"), r)
check("alles wie vorher", git(d, "rev-parse", "HEAD") == head_before
      and not (d / ".git" / "rebase-merge").exists() and not (d / ".git" / "rebase-apply").exists()
      and (d / "modules" / "new.nix").read_text() == "# mine, untracked\n")

print("\n6. Oberfläche und Texte")
gjs = (ROOT / "nico/static/js/git.js").read_text(encoding="utf-8")
ujs = (ROOT / "nico/static/js/ui.js").read_text(encoding="utf-8")
check("Startdialog: Karte merge", 'data-card="merge"' in gjs and "check.can_merge" in gjs
      and "'/api/git/merge-remote'" in gjs)
check("abgelehntes Hochladen: Knopf", "_push-err-merge" in ujs and "NOT_FAST_FORWARD" in ujs
      and "push: true" in ujs)
for lang in ("de", "en", "es", "fr", "ja", "ru", "zh"):
    L = json.loads((ROOT / f"nico/static/lang/{lang}.json").read_text(encoding="utf-8"))
    keys = ["git.guard.s2.mergeTitle", "git.guard.s2.mergeDesc", "git.guard.s2.mergeBtn",
            "git.guard.s2.mergeBlocked", "git.guard.s2.mergeError", "git.pushMergeBtn",
            "errors.ERR_GIT_MERGE_OVERLAP", "errors.ERR_GIT_MERGE_DIRTY", "errors.ERR_GIT_MERGE_FAILED"]
    check(f"Texte {lang}", all(L.get(k) for k in keys), [k for k in keys if not L.get(k)])

print("\n" + ("ALLE PRÜFUNGEN BESTANDEN" if not fails else f"FEHLGESCHLAGEN: {len(fails)}"))
sys.exit(1 if fails else 0)
