#!/usr/bin/env python3
"""NiCo aus NiCo Tray aktualisieren (Martin, 2026-12-25; gebaut 2026-12-27).

„NiCo aktualisieren“ auch im Tray-Menü, ohne dass NiCo offen ist. Läuft
NiCo, gibt der Tray das Update an NiCo ab (Frage + Monitor dort), statt
selbst `nix profile upgrade` neben einem Rebuild zu starten.

Mit einem nachgebauten `nix` auf PATH und einer Attrappe statt D-Bus:

  1. Menü: Eintrag nur für einen NiCo aus dem Nix-Store, gesperrt während er läuft
  2. NiCo läuft (Web): Browser mit ?do=selfupdate, kein eigenes Update
  3. NiCo Terminal läuft: Hinweis, kein Update
  4. Freigabe aus: Frage Einmal/Immer; Einmal speichert nichts, Immer setzt den Schalter
  5. Update: neu → alt → neu; schon aktuell; Fehler; nicht installiert
  6. Ausgabe im Protokoll-Archiv, Archiv-Anzeige kennt „selfupdate“
  7. Web: ?do=selfupdate öffnet die Frage des Hilfe-Menüs

Lauf: nix-shell shell.nix --run "python testing/routes/test_tray_selfupdate.py"
"""
import json, os, stat, sys, tempfile, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

xdg = Path(tempfile.mkdtemp(prefix="nico-xdg-"))
os.environ["XDG_CONFIG_HOME"] = str(xdg)
os.environ["XDG_CACHE_HOME"] = str(xdg / "cache")
os.environ["XDG_RUNTIME_DIR"] = str(xdg)
(xdg / "nico").mkdir(parents=True)
SETTINGS = xdg / "nico" / "settings.json"
SETTINGS.write_text(json.dumps({"language": "de"}), encoding="utf-8")

OLD, NEW = "/nix/store/aaaa-nico-0.36.0", "/nix/store/bbbb-nico-0.37.0"
bindir = Path(tempfile.mkdtemp(prefix="nico-fakenix-"))
state = bindir / "state"
state.write_text(OLD, encoding="utf-8")
(bindir / "nix").write_text(f"""#!/bin/sh
case "$*" in
  *"profile list --json"*)
    [ "$FAKE_NIX" = "none" ] && {{ echo '{{"elements":{{}}}}'; exit 0; }}
    printf '{{"elements":{{"nico":{{"originalUrl":"github:DSpayreR6/nico","storePaths":["%s"]}}}}}}' "$(cat {state})"
    ;;
  *"profile upgrade"*)
    echo "fetching github:DSpayreR6/nico"
    case "$FAKE_NIX" in
      new)  echo {NEW} > {state} ;;
      fail) echo "error: unable to download" >&2; exit 1 ;;
    esac
    ;;
esac
""", encoding="utf-8")
(bindir / "nix").chmod(0o755)
os.environ["PATH"] = f"{bindir}:{os.environ['PATH']}"

from nico import config_manager, hostread, instance, rebuildlog, selfupdate  # noqa: E402
from nico.tray import app as tray_app, dbus_tray  # noqa: E402

DE = json.loads((ROOT / "nico" / "static" / "lang" / "de.json").read_text(encoding="utf-8"))
selfupdate.store_version = lambda s: {OLD: "0.36.0 (aaaa)", NEW: "0.37.0 (bbbb)"}.get(s, "")

fails = []
def check(label, cond, got=None):
    print(("  OK   " if cond else "  FAIL ") + label + ("" if cond or got is None else f"  (war: {got})"))
    if not cond: fails.append(label)

class FakeTray:
    def __init__(self, *a, **k):
        self.notes, self.menu = [], []
    def notify(self, title, body, actions=None, on_action=None):
        self.notes.append((body, actions, on_action))
    def set_menu(self, items): self.menu = items
    def set_tooltip(self, *a): pass
    def set_icon(self, *a, **k): pass
dbus_tray.Tray = FakeTray
opened = []
instance.open_running_page = lambda port, suffix: opened.append((port, suffix))

ta = tray_app.TrayApp()

def finish():
    """Wait for the update thread, then hand its result over as tick() does."""
    for _ in range(100):
        if not ta._todo.empty():
            break
        time.sleep(0.05)
    ta._todo.get_nowait()()

print("1. Menü")
check("aus einem Checkout: kein Eintrag", ta.self_store is None)
items = dict(tray_app.menu_items(DE, None))
check("… nicht im Menü", tray_app.M_SELF_UPD not in items)
items = dict(tray_app.menu_items(DE, None, self_upd="ready"))
check("installiert: „NiCo aktualisieren“",
      items[tray_app.M_SELF_UPD]["label"] == ("s", DE["header.helpUpdate"])
      and items[tray_app.M_SELF_UPD]["enabled"] == ("b", True), items.get(tray_app.M_SELF_UPD))
items = dict(tray_app.menu_items(DE, None, self_upd="busy", self_line="läuft"))
check("während des Updates gesperrt, mit Zeile",
      items[tray_app.M_SELF_UPD]["enabled"] == ("b", False)
      and items[tray_app.M_SELF_LINE]["label"] == ("s", "läuft"))
ta.self_store = OLD
ta.refresh()
check("refresh() zeigt den Eintrag", tray_app.M_SELF_UPD in dict(ta.tray.menu))
ta.tray.menu.clear()
ta.click(tray_app.M_SELF_UPD)    # nothing runs, no release yet: the question

print("\n2. NiCo läuft (Web)")
ta.tray.notes.clear()
instance.write(8425, "x")
ta.self_update()
check("Browser mit ?do=selfupdate", opened == [(8425, "?do=selfupdate")], opened)
check("kein eigenes Update", not ta.self_busy and ta.tray.notes == [], ta.tray.notes)

print("\n3. NiCo Terminal läuft")
instance.write(8426, "x", ui="terminal")
ta.self_update()
check("Hinweis auf NiCo Terminal", ta.tray.notes and ta.tray.notes[-1][0] == DE["tray.selfUpdTerminal"],
      ta.tray.notes)
check("… kein Update, kein Browser", not ta.self_busy and len(opened) == 1)
instance.remove()

print("\n4. Freigabe aus")
os.environ["FAKE_NIX"] = "new"
ta.tray.notes.clear()
ta.self_update()
body, actions, cb = ta.tray.notes[-1]
check("Frage mit Einmal/Immer", body == DE["hostRead.askProfile"]
      and [k for k, _ in actions] == ["once", "always"], ta.tray.notes[-1])
check("… noch kein Update", not ta.self_busy)
cb("once")
check("Einmal: Update läuft", ta.self_busy and ta.self_line == DE["tray.selfUpdRunning"])
check("… nichts gespeichert", not hostread.allowed(hostread.PROFILE))
finish()

print("\n5. Update")
check("neu: Meldung alt → neu", ta.tray.notes[-1][0].startswith("NiCo ist aktualisiert: 0.36.0 (aaaa) → 0.37.0 (bbbb)"),
      ta.tray.notes[-1])
check("… Eintrag wieder frei", not ta.self_busy)
ta.self_store = NEW
ta.tray.notes.clear()
ta.self_update()
cb = ta.tray.notes[-1][2]
cb("always")
check("Immer: Schalter gesetzt", hostread.allowed(hostread.PROFILE))
os.environ["FAKE_NIX"] = "same"
finish()
check("schon aktuell", ta.tray.notes[-1][0] == DE["selfupdate.upToDate"].replace("{0}", "0.37.0 (bbbb)"),
      ta.tray.notes[-1])
os.environ["FAKE_NIX"] = "fail"
ta.tray.notes.clear()
ta.self_update()
check("Freigabe gespeichert: keine Frage mehr", ta.tray.notes[0][1] is None, ta.tray.notes)
finish()
msg = ta.tray.notes[-1][0]
check("Fehler: Meldung mit Protokoll", msg.startswith("NiCo-Update fehlgeschlagen:") and "selfupdate" in msg, msg)
os.environ["FAKE_NIX"] = "none"
ta.self_update()
finish()
check("nicht installiert: Grund", ta.tray.notes[-1][0] == DE["tray.selfUpdFailed"].replace(
      "{0}", DE["errors.ERR_NOT_INSTALLED"]), ta.tray.notes[-1])

print("\n6. Protokoll-Archiv")
logs = sorted(p.name for p in rebuildlog.log_dir().glob("*selfupdate*"))
check("drei Läufe im Archiv", len(logs) == 3 and sum("_failed" in n for n in logs) == 1, logs)
failed = [p for p in rebuildlog.log_dir().glob("*selfupdate*failed*")]
check("… mit der Ausgabe", failed and "unable to download" in failed[0].read_text(encoding="utf-8"))
js = (ROOT / "nico" / "static" / "js" / "rebuild.js").read_text(encoding="utf-8")
check("Archiv-Anzeige nennt „NiCo aktualisieren“", "l.mode === 'selfupdate' ? t('header.helpUpdate')" in js)

print("\n7. Web")
ui = (ROOT / "nico" / "static" / "js" / "ui.js").read_text(encoding="utf-8")
check("?do=selfupdate öffnet die Frage des Hilfe-Menüs",
      "get('do') === 'selfupdate'" in ui and "getElementById('selfupdate-btn')?.click()" in ui)

print("\n" + ("ALLE PRÜFUNGEN BESTANDEN" if not fails else f"FEHLGESCHLAGEN: {len(fails)}"))
sys.exit(1 if fails else 0)
