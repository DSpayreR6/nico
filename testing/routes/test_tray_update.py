#!/usr/bin/env python3
"""Updates vom Remote-Repository aus NiCo Tray (manifest 0.31.0, Teil 2b1).

Entscheidungen Martin 2026-12-20: nachsehen beim Start und auf Klick, holen
nur per fast-forward, Validator davor (Warnung/Fehler = Abbruch), dann den
Dienst starten; jeder Abbruch wird gemeldet; NiCo baut nicht, während das
Update läuft.

Mit echten Git-Repositories (ein Remote-Repository, zwei Klone), ohne systemd:
Validator und Dienststart werden übergeben.

1. check(): fehlender Symlink, kein Remote, kein Upstream, nichts Neues,
   Neues, lokale Änderungen, auseinander, nicht erreichbar, Netz kommt später
2. install(): holt, Validator hält an (Warnung) oder lässt durch (Hinweis),
   Dienst läuft schon, Start scheitert
3. NiCo: kein Rebuild/keine Generation/keine Vorab-Analyse während des
   Updates, Probelauf erlaubt; Status meldet Ungespeichertes
4. Tray: jeder Abbruch hat seinen Text; Log-Archiv kennt „upgrade“

Lauf: nix-shell shell.nix --run "python testing/routes/test_tray_update.py"
"""
import json, os, re, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

xdg = Path(tempfile.mkdtemp(prefix="nico-xdg-"))
os.environ["XDG_CONFIG_HOME"] = str(xdg)
os.environ["XDG_CACHE_HOME"] = str(xdg / "cache")
work = Path(tempfile.mkdtemp(prefix="nico-upd-"))
cfg = work / "cfg"
(xdg / "nico").mkdir(parents=True)
(xdg / "nico" / "settings.json").write_text(
    json.dumps({"nixos_config_dir": str(cfg), "language": "de", "git_sync": False}),
    encoding="utf-8")

from nico import autoupgrade, rebuildlog  # noqa: E402
from nico.tray import app as tray_app, update  # noqa: E402

fails = []
def check(label, cond, got=None):
    print(("  OK   " if cond else "  FAIL ") + label + ("" if cond or got is None else f"  (war: {got})"))
    if not cond: fails.append(label)

ID = ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
def git(cwd, *args):
    r = subprocess.run(["git", *ID, *args], cwd=cwd, capture_output=True, text=True)
    assert r.returncode == 0, (args, r.stdout, r.stderr)
    return r.stdout.strip()

def commit(cwd, name, text):
    (Path(cwd) / name).write_text(text, encoding="utf-8")
    git(cwd, "add", name)
    git(cwd, "commit", "-qm", name)

def no_wait(_):
    pass

remote = work / "remote.git"
git(work, "init", "-q", "--bare", "-b", "main", str(remote))
seed = work / "seed"
git(work, "clone", "-q", str(remote), str(seed))
git(seed, "checkout", "-q", "-b", "main")
commit(seed, "configuration.nix", "{ ... }: { }\n")
git(seed, "push", "-q", "-u", "origin", "main")
git(work, "clone", "-q", str(remote), str(cfg))
other = work / "other"                     # the second machine that uploads
git(work, "clone", "-q", str(remote), str(other))

etc = work / "etc-nixos"
autoupgrade.ETC_NIXOS = etc


print("1. check()")
r = update.check(str(cfg), sleep=no_wait, wait=0)
check("ohne /etc/nixos: missing_link", r.kind == "missing_link", r)
etc.symlink_to(cfg)
plain = work / "plain"
git(work, "init", "-q", str(plain))
autoupgrade.ETC_NIXOS = work / "etc-plain"
autoupgrade.ETC_NIXOS.symlink_to(plain)
r = update.check(str(plain), sleep=no_wait, wait=0)
check("ohne Remote: missing_remote", r.kind == "missing_remote", r)
git(plain, "remote", "add", "origin", str(remote))
commit(plain, "x.nix", "{ }\n")
r = update.check(str(plain), sleep=no_wait, wait=0)
check("ohne Upstream: no_upstream", r.kind == "no_upstream", r)
autoupgrade.ETC_NIXOS = etc

r = update.check(str(cfg), sleep=no_wait, wait=0)
check("nichts Neues: none", r.kind == "none", r)
commit(other, "a.nix", "{ a = 1; }\n")
git(other, "push", "-q")
r = update.check(str(cfg), sleep=no_wait, wait=0)
check("Neues: available mit Anzahl 1", (r.kind, r.count) == ("available", 1), r)
check("nachsehen ändert nichts", not (cfg / "a.nix").exists())

(cfg / "configuration.nix").write_text("{ ... }: { x = 1; }\n", encoding="utf-8")
r = update.check(str(cfg), sleep=no_wait, wait=0)
check("ungespeicherte Änderung: local", r.kind == "local", r)
git(cfg, "checkout", "-q", "--", "configuration.nix")
(cfg / "fremd.txt").write_text("x", encoding="utf-8")
r = update.check(str(cfg), sleep=no_wait, wait=0)
check("unversionierte Datei hält nicht auf", r.kind == "available", r)
(cfg / "fremd.txt").unlink()

calls = []
def flaky(d):
    calls.append(1)
    return (len(calls) >= 3, "Could not resolve host")
slept = []
r = update.check(str(cfg), fetch=flaky, sleep=slept.append, wait=1000)
check("Netz kommt nach zwei Versuchen: available", r.kind == "available" and len(calls) == 3, (r, calls))
check("… dazwischen gewartet", slept == [update.NET_STEP, update.NET_STEP], slept)
r = update.check(str(cfg), fetch=lambda d: (False, "Could not resolve host"), sleep=no_wait, wait=0)
check("kein Netz: unreachable mit Grund", r.kind == "unreachable" and "resolve" in r.detail, r)


print("\n2. install()")
started = []
def start():
    started.append(1)
    return True, ""
warn = lambda d: [{"severity": "warning", "rule_id": "x", "message": "Warnung"}]
info = lambda d: [{"severity": "info", "rule_id": "y", "message": "Hinweis"}]

r = update.install(str(cfg), validate=info, start=start, running=lambda: True)
check("Dienst läuft schon: running", r.kind == "running" and not started, r)
check("… und nichts geholt", not (cfg / "a.nix").exists())

r = update.install(str(cfg), validate=warn, start=start, running=lambda: False)
check("Warnung: validator, Dienst nicht gestartet", (r.kind, r.count) == ("validator", 1) and not started, r)
check("… geholter Stand bleibt liegen", (cfg / "a.nix").exists())

commit(other, "b.nix", "{ b = 1; }\n")
git(other, "push", "-q")
update.check(str(cfg), sleep=no_wait, wait=0)
r = update.install(str(cfg), validate=info, start=start, running=lambda: False)
check("nur Hinweise: started", r.kind == "started" and started, r)
check("… neuer Stand geholt", (cfg / "b.nix").exists())
check("… gleich mit dem Remote-Repository",
      git(cfg, "rev-parse", "HEAD") == git(cfg, "rev-parse", "@{u}"))

commit(other, "c.nix", "{ c = 1; }\n")
git(other, "push", "-q")
update.check(str(cfg), sleep=no_wait, wait=0)
r = update.install(str(cfg), validate=info, start=lambda: (False, "Access denied"),
                   running=lambda: False)
check("Start scheitert: start mit Grund", r.kind == "start" and "denied" in r.detail, r)

commit(cfg, "local.nix", "{ }\n")
commit(other, "d.nix", "{ d = 1; }\n")
git(other, "push", "-q")
r = update.check(str(cfg), sleep=no_wait, wait=0)
check("eigener Sicherungspunkt + Neues: diverged", r.kind == "diverged", r)
r = update.install(str(cfg), validate=info, start=start, running=lambda: False)
check("… install holt dann nicht", r.kind == "merge" and not (cfg / "d.nix").exists(), r)


print("\n3. NiCo während des Updates")
from nico import server  # noqa: E402
from nico.routes import rebuild as rb  # noqa: E402
client = server.create_app().test_client()
orig = rb.upgrade_running
rb.upgrade_running = lambda: True
for kind in ("rebuild", "generation", "precheck"):
    code = rb.reserve(kind)
    check(f"{kind}: ERR_BUSY_UPGRADE", code == "ERR_BUSY_UPGRADE", code)
    if code is None:
        rb.release()
code = rb.reserve("dryrun")
check("Probelauf bleibt erlaubt", code is None, code)
if code is None:
    rb.release()
rb.upgrade_running = orig
code = rb.reserve("rebuild")
check("ohne Update: Rebuild frei", code is None, code)
if code is None:
    rb.release()
d = client.get("/api/rebuild/status").get_json()
check("Status meldet Ungespeichertes", "unsaved" in d and d["unsaved"] == 0, d)


print("\n4. Tray")
de = json.loads((ROOT / "nico/static/lang/de.json").read_text(encoding="utf-8"))  # outside-config
check("jeder Abbruch hat seinen Text", set(tray_app.WHY) == set(update.ABORTS),
      set(tray_app.WHY) ^ set(update.ABORTS))
check("… und der steht in der Sprachdatei", all(k in de for k in tray_app.WHY.values()))
items = dict(tray_app.menu_items(de, None, None, {"line": "Zuletzt gesucht", "busy": None, "available": 2}))
check("Menü: Installieren mit Anzahl", "2" in items[tray_app.M_UPD_INSTALL]["label"][1], items)
check("Menü: Jetzt nach Updates suchen", items[tray_app.M_UPD_CHECK]["label"][1] == de["tray.updCheck"])
check("Menü: Zeile „Zuletzt gesucht“", items[tray_app.M_UPD_LINE]["label"][1] == "Zuletzt gesucht")
items = dict(tray_app.menu_items(de, None, None, {"line": None, "busy": "check", "available": 0}))
check("während der Suche gesperrt, kein Installieren",
      items[tray_app.M_UPD_CHECK]["enabled"] == ("b", False) and tray_app.M_UPD_INSTALL not in items)
check("ohne Dienst: keine Update-Einträge",
      tray_app.M_UPD_CHECK not in dict(tray_app.menu_items(de, None, None, None)))

print("\n5. Tray-Ablauf mit Attrappe statt D-Bus")
import time as _time  # noqa: E402
from nico.tray import dbus_tray  # noqa: E402
class FakeTray:
    def __init__(self, *a, **k):
        self.notes, self.menu = [], []
    def notify(self, title, body, actions=None, on_action=None):
        self.notes.append((body, actions, on_action))
    def set_menu(self, items): self.menu = items
    def set_tooltip(self, *a): pass
    def set_icon(self, *a, **k): pass
dbus_tray.Tray = FakeTray
ta = tray_app.TrayApp()
ta.upd_known = True
ta._checked(update.Result("none"), manual=False)
check("nichts Neues beim Start: keine Meldung", ta.tray.notes == [], ta.tray.notes)
check("… aber die Zeile", ta.upd_line.startswith("Zuletzt gesucht") and "kein Update" in ta.upd_line,
      ta.upd_line)
ta._checked(update.Result("none"), manual=True)
check("nichts Neues auf Klick: Meldung", ta.tray.notes[-1][0] == de["tray.updNone"], ta.tray.notes)
ta._checked(update.Result("available", 3), manual=False)
body, actions, cb = ta.tray.notes[-1]
check("Neues: Meldung mit Installieren/Später",
      "3" in body and [k for k, _ in actions] == ["install", "later"], ta.tray.notes[-1])
check("… Installieren im Menü", ta.upd_available == 3)
calls = []
ta.start_install = lambda: calls.append(1)
cb("later")
check("Später: nichts", calls == [])
cb("install")
check("Installieren: Installation", calls == [1])
del ta.start_install
ta._checked(update.Result("diverged", 2), manual=False)
check("Abbruch: Meldung „Kein automatisches Update: …“",
      ta.tray.notes[-1][0].startswith("Kein automatisches Update:") and "auseinander" in ta.tray.notes[-1][0],
      ta.tray.notes[-1])
check("… Zeile bleibt stehen", ta.upd_line == ta.tray.notes[-1][0])
ta._installed(update.Result("validator", 2))
check("Validator: Anzahl in der Meldung", "2 Warnungen" in ta.tray.notes[-1][0], ta.tray.notes[-1])
ta._installed(update.Result("started"))
check("gestartet: Zeile weg, Lauf zeigt sich selbst", ta.upd_line is None and ta.upd_available == 0)
items = dict(tray_app.menu_items(de, None, None, None, "ready"))
check("Jetzt umstellen angeboten (b2)", items[tray_app.M_SWITCH_NOW]["label"][1] == de["tray.switchNow"]
      and items[tray_app.M_SWITCH_NOW]["enabled"] == ("b", True), items.get(tray_app.M_SWITCH_NOW))
items = dict(tray_app.menu_items(de, None, None, None, "busy"))
check("… während des Umstellens gesperrt", items[tray_app.M_SWITCH_NOW]["enabled"] == ("b", False))
check("… sonst nicht im Menü", tray_app.M_SWITCH_NOW not in dict(tray_app.menu_items(de, None)))
sent = []
orig_sc = update._systemctl
update._systemctl = lambda *a: (sent.append(a), (0, ""))[1]
ta.switch_now()
check("Jetzt umstellen startet nico-activate ohne Passwortfrage",
      sent and sent[-1] == ("start", "--no-block", "--no-ask-password", "nico-activate.service"), sent)
check("… und merkt sich das Umstellen", ta._switching)
update._systemctl = lambda *a: (1, "Access denied")
ta._switching = False
ta.switch_now()
check("Start abgelehnt: Meldung mit Grund", "Access denied" in ta.tray.notes[-1][0] and not ta._switching,
      ta.tray.notes[-1])
update._systemctl = orig_sc
orig_check = update.check
update.check = lambda d: update.Result("none")
ta.start_check(manual=True)
check("Suche läuft: gesperrt", ta.upd_busy == "check")
for _ in range(50):
    if not ta._todo.empty():
        break
    _time.sleep(0.05)
ta._todo.get_nowait()()
check("Ergebnis kommt über die Warteschlange", ta.upd_busy is None and "kein Update" in ta.upd_line)
update.check = orig_check
p = rebuildlog.new_path("upgrade", "laptop", True)
p.parent.mkdir(parents=True, exist_ok=True)
p.write_text("log", encoding="utf-8")
names = [(e.get("mode"), e.get("host")) for e in rebuildlog.list_logs()]
check("Log-Archiv: upgrade mit Host", ("upgrade", "laptop") in names, names)
js = (ROOT / "nico/static/js/rebuild.js").read_text(encoding="utf-8")  # outside-config
check("Log-Liste nennt das Update beim Namen", "l.mode === 'upgrade' ? t('tray.jobUpgrade')" in js)

print()
if fails:
    print(f"{len(fails)} Prüfung(en) fehlgeschlagen.")
    sys.exit(1)
print("Alle Prüfungen bestanden.")
