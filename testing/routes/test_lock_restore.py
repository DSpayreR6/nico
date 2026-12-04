#!/usr/bin/env python3
"""flake.lock nach gescheitertem Rebuild mit Flake-Update (2026-12-04).

Anlass: Am 2026-11-29 scheiterte ein Rebuild mit `nix flake update`, weil
nixpkgs 78cc855 VirtualBox brach. Die neue flake.lock blieb ungebaut auf der
Platte, und der nächste Commit („NiCo: local changes“) nahm sie mit.
Entscheidung Martin: nach dem Fehlschlag fragen, ob die flake.lock aus dem
letzten Sicherungspunkt wiederhergestellt wird – nur diese Datei, die
übrigen ungebauten Änderungen bleiben. Ohne Versionierung keine Frage.

Geprüft wird:
  1. git_manager.differs_from_head: nur bei Repo, Datei in HEAD, echter
     Datei (kein Link) und abweichendem Inhalt
  2. restore_from_head: holt nur die flake.lock zurück (Arbeitsbaum und
     Index), andere Änderungen bleiben, kein neuer Commit; ein zweiter
     Aufruf ist folgenlos; ohne Repo ERR_NO_GIT_REPO; ein Link bleibt
  3. lock_restore_offered: nur bei Flake-Update, Fehlschlag und nicht
     Status 4 (aktiviert mit Warnungen)
  4. Route /api/rebuild/restore-lock: CSRF, stellt wieder her
  5. Dry-Run macht kein Flake-Update mehr
  6. Sprachschlüssel in allen sieben Sprachen

Lauf: nix-shell shell.nix --run "python testing/routes/test_lock_restore.py"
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
    json.dumps({"nixos_config_dir": str(cfg), "language": "de", "git_sync": False}),
    encoding="utf-8")
(cfg / "config.json").write_text(json.dumps({"hosts_dir": "hosts"}), encoding="utf-8")
(cfg / "configuration.nix").write_text("{ ... }: { }\n", encoding="utf-8")

from nico import git_manager, server  # noqa: E402
from nico.routes import rebuild as rb  # noqa: E402

fails = []


def check(label, cond, got=None):
    print(("  OK   " if cond else "  FAIL ") + label
          + ("" if cond or got is None else f"  (war: {got})"))
    if not cond:
        fails.append(label)


def git(*args, cwd=cfg):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True).stdout


OLD = '{"nodes": {"nixpkgs": {"locked": {"rev": "2786a2a"}}}}\n'
NEW = '{"nodes": {"nixpkgs": {"locked": {"rev": "78cc855"}}}}\n'
lock = cfg / "flake.lock"

# ── 1. ohne Repository ───────────────────────────────────────────────────────
lock.write_text(NEW, encoding="utf-8")
check("ohne Repo: keine Abweichung", git_manager.differs_from_head(str(cfg), "flake.lock") is False)
ok, msg = git_manager.restore_from_head(str(cfg), "flake.lock")
check("ohne Repo: ERR_NO_GIT_REPO", not ok and msg == git_manager.ERR_NO_GIT_REPO, (ok, msg))
check("ohne Repo: keine Frage", rb.lock_restore_offered(str(cfg), True, False, False) is False)

# ── Repository mit Sicherungspunkt ───────────────────────────────────────────
lock.write_text(OLD, encoding="utf-8")
git("init", "-q")
git("config", "user.email", "t@t")
git("config", "user.name", "t")
git("add", "-A")
git("commit", "-q", "-m", "start")
head_before = git("rev-parse", "HEAD").strip()

check("gleich HEAD: keine Abweichung", git_manager.differs_from_head(str(cfg), "flake.lock") is False)

# Flake-Update schreibt neue Lock, Nutzer hat außerdem eine eigene Änderung,
# und der Rebuild hat alles vorgemerkt (git add), wie stage_all es tut.
lock.write_text(NEW, encoding="utf-8")
(cfg / "configuration.nix").write_text("{ ... }: { programs.gittyup = true; }\n", encoding="utf-8")
git("add", "-A")
check("neue Lock: Abweichung", git_manager.differs_from_head(str(cfg), "flake.lock") is True)

# ── 3. wann gefragt wird ─────────────────────────────────────────────────────
check("Fehlschlag mit Update: Frage", rb.lock_restore_offered(str(cfg), True, False, False) is True)
check("Erfolg: keine Frage", rb.lock_restore_offered(str(cfg), True, True, False) is False)
check("Status 4: keine Frage", rb.lock_restore_offered(str(cfg), True, False, True) is False)
check("ohne Update: keine Frage", rb.lock_restore_offered(str(cfg), False, False, False) is False)

# ── 2. Wiederherstellen ──────────────────────────────────────────────────────
ok, msg = git_manager.restore_from_head(str(cfg), "flake.lock")
check("Wiederherstellen gelingt", ok and msg == "", (ok, msg))
check("Lock wieder alter Stand", lock.read_text(encoding="utf-8") == OLD)
check("Lock auch im Index sauber", "flake.lock" not in git("status", "--porcelain"),
      git("status", "--porcelain"))
check("eigene Änderung bleibt", "gittyup" in (cfg / "configuration.nix").read_text(encoding="utf-8"))
check("eigene Änderung bleibt vorgemerkt", "M  configuration.nix" in git("status", "--porcelain"),
      git("status", "--porcelain"))
check("kein neuer Commit", git("rev-parse", "HEAD").strip() == head_before)
ok, msg = git_manager.restore_from_head(str(cfg), "flake.lock")
check("zweiter Aufruf folgenlos", ok and msg == "", (ok, msg))
check("danach keine Frage mehr", rb.lock_restore_offered(str(cfg), True, False, False) is False)

# Link nach außen: nie anfassen.
outside = Path(tempfile.mkdtemp(prefix="nico-out-")) / "flake.lock"
outside.write_text(NEW, encoding="utf-8")
lock.unlink()
lock.symlink_to(outside)
check("Link: keine Abweichung", git_manager.differs_from_head(str(cfg), "flake.lock") is False)
ok, _ = git_manager.restore_from_head(str(cfg), "flake.lock")
check("Link bleibt Link mit Inhalt", ok and lock.is_symlink()
      and outside.read_text(encoding="utf-8") == NEW)
lock.unlink()
git("checkout", "HEAD", "--", "flake.lock")

# ── 4. Route ─────────────────────────────────────────────────────────────────
app = server.create_app()
client = app.test_client()
page = client.get("/").get_data(as_text=True)
csrf = re.search(r'<meta name="csrf-token" content="([^"]+)"', page).group(1)
H = {"X-CSRF-Token": csrf, "Content-Type": "application/json"}

lock.write_text(NEW, encoding="utf-8")
r = client.post("/api/rebuild/restore-lock")
check("Route ohne CSRF abgewiesen", r.status_code in (400, 403), r.status_code)
check("ohne CSRF unverändert", lock.read_text(encoding="utf-8") == NEW)
r = client.post("/api/rebuild/restore-lock", headers=H)
d = r.get_json() or {}
check("Route stellt wieder her", d.get("success") is True
      and lock.read_text(encoding="utf-8") == OLD, d)

# ── 5. Dry-Run ohne Flake-Update ─────────────────────────────────────────────
src = (ROOT / "nico" / "routes" / "rebuild.py").read_text(encoding="utf-8")
dry = src[src.index("def _dry_run_compute"):]
dry = dry[:dry.index("\n    def ", 10) if "\n    def " in dry[10:] else len(dry)]
check("Dry-Run ruft kein nix flake update", '"flake", "update"' not in dry)

# ── 6. Texte ─────────────────────────────────────────────────────────────────
KEYS = ("rebuild.lockRestore.text", "rebuild.lockRestore.restore",
        "rebuild.lockRestore.keep", "rebuild.lockRestore.done")
for code in ("de", "en", "es", "fr", "ja", "ru", "zh"):
    texts = json.loads((ROOT / "nico" / "static" / "lang" / f"{code}.json").read_text(encoding="utf-8"))
    check(f"{code}: Schlüssel vollständig",
          all(texts.get(k) and texts[k] != "__TODO__" for k in KEYS))
    check(f"{code}: ERR_DRY_UPDATE_FAILED entfernt", "errors.ERR_DRY_UPDATE_FAILED" not in texts)

print()
if fails:
    print(f"{len(fails)} FEHLER")
    sys.exit(1)
print("ALLES GRÜN")
