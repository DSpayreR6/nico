"""Test: NiCo Terminal, der Startassistent (setup.js handleSetup,
showImportOverlay, initImportManual) – NiCo startet ohne eingerichtete
Config, und „Neue Config einrichten“ aus der Config-Verwaltung.

Eigener Aufbau (nicht terminal_env: dort ist schon eine Config da).
"""
import json, os, pathlib, subprocess, sys, tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
tmp = pathlib.Path(tempfile.mkdtemp())
for k, v in {"XDG_CONFIG_HOME": tmp / "xdg", "XDG_CACHE_HOME": tmp / "cache",
             "XDG_RUNTIME_DIR": tmp / "run"}.items():
    v.mkdir(parents=True, exist_ok=True)
    os.environ[k] = str(v)
(tmp / "xdg" / "nico").mkdir()
SETTINGS = tmp / "xdg" / "nico" / "settings.json"
SETTINGS.write_text(json.dumps({"language": "de", "options_asked": True, "git_sync": False}),
                    encoding="utf-8")
os.environ["GIT_AUTHOR_NAME"] = os.environ["GIT_COMMITTER_NAME"] = "t"
os.environ["GIT_AUTHOR_EMAIL"] = os.environ["GIT_COMMITTER_EMAIL"] = "t@t"

from nico import config_manager, generator  # noqa: E402
config_manager.APP_SETTINGS_FILE = SETTINGS
# the config to import: somewhere on this machine (a USB stick)
src = tmp / "stick" / "cfg"
src.mkdir(parents=True)
(src / "configuration.nix").write_text(
    generator.generate_configuration_nix({"hostname": "vomstick", "username": "nico"}), encoding="utf-8")

from nico.terminal import runtime  # noqa: E402
from nico.terminal.client import Client  # noqa: E402
from nico.terminal.app import NicoTerminal, DE  # noqa: E402
from textual.widgets import Input, OptionList  # noqa: E402

fails = []
def check(label, cond, got=None):
    print(("  OK   " if cond else "  FAIL ") + label + ("" if cond or got is None else f"  (war: {got})"))
    if not cond: fails.append(label)


server = runtime.Server().start()
client = Client(server.port, server.token)


def texts(scr, sel="Static"):
    return " ".join(str(w.render()) for w in scr.query(sel))


def name(app):
    return type(app.screen).__name__


async def browse_to(p, app, path):
    """In the folder window: step by step down to `path`."""
    scr = app.screen
    while True:                     # up to /
        ol = scr.query_one("#db-list", OptionList)
        if not ol.option_count or ol.get_option_at_index(0).id != "..":
            break
        ol.highlighted = 0
        ol.action_select()
        await p.pause(0.15)
    for part in pathlib.Path(path).parts[1:]:
        ol = scr.query_one("#db-list", OptionList)
        idx = next(i for i in range(ol.option_count) if ol.get_option_at_index(i).id == "d:" + part)
        ol.highlighted = idx
        ol.action_select()
        await p.pause(0.15)


async def run():
    print("7f. Startassistent")
    target = tmp / "home" / "nixos-config"
    app = NicoTerminal(client)
    async with app.run_test(size=(150, 50)) as p:
        await p.pause(1.0)
        scr = app.screen
        check("ohne Config: Assistent", name(app) == "Setup", name(app))
        check("Begrüßung aus der Sprachdatei", DE["setup.title"] in texts(scr, "Label"))
        scr.query_one("#su-dir", Input).value = ""
        await p.click("#go"); await p.pause(0.4)
        check("leer: Fehler", DE["setup.errNoDir"] in str(scr.query_one("#su-err").render()))
        scr.query_one("#su-dir", Input).value = str(target)
        await p.click("#go"); await p.pause(0.5)
        check("fehlt: anlegen?", name(app) == "Dialog" and DE["setup.confirmSuffix"] in texts(app.screen))
        await p.click("#ok"); await p.pause(0.8)
        check("angelegt", target.is_dir())
        check("Import-Fenster mit /etc/nixos-Zeile", name(app) == "ImportSources"
              and bool(app.screen.query("#src-etc")), name(app))
        await p.click("#src-dir"); await p.pause(0.6)
        check("Ordnerauswahl", name(app) == "DirBrowser", name(app))
        await browse_to(p, app, str(src))
        check("… im Stick-Ordner", str(app.screen.query_one("#db-path").render()).endswith(str(src)))
        await p.click("#ok"); await p.pause(0.6)
        check("gefunden: importieren?", name(app) == "Dialog" and "configuration.nix gefunden" in texts(app.screen),
              name(app))
        await p.click("#ok"); await p.pause(0.4)
        check("Bearbeitungsart", name(app) == "ImportMode", name(app))
        await p.click("#m-p"); await p.pause(1.5)
        if name(app) == "Dialog" and DE["import.backupYes"] in texts(app.screen, "Button"):
            await p.click("#ok"); await p.pause(1.5)
        check("importiert", "vomstick" in (target / "configuration.nix").read_text(), name(app))
        check("Symlink-Frage", name(app) == "Choice" and "/etc/nixos" in texts(app.screen), name(app))
        await p.click("#ch-no"); await p.pause(1.5)
        check("Hauptfenster mit der importierten Config", app.screen is app.screen_stack[0]
              and app.values.get("hostname") == "vomstick", (name(app), app.values.get("hostname")))
        check("eingerichtet", config_manager.get_nixos_config_dir() == str(target)
              and config_manager.own_config_dir() == str(target))

        print("\nNeue Config für einen anderen Rechner")
        app._menu_choice("configs"); await p.pause(0.6)
        await p.click("#add"); await p.pause(0.4)
        check("wofür?", name(app) == "Choice" and DE["cfgmgr.addAsk"] in texts(app.screen))
        await p.click("#ch-other"); await p.pause(0.5)
        scr = app.screen
        check("Assistent mit Hinweis und Abbrechen", name(app) == "Setup"
              and DE["cfgmgr.addHint"] in texts(scr) and bool(scr.query("#cancel")), name(app))
        await p.click("#cancel"); await p.pause(1.0)
        check("Abbrechen: zurück, nichts geändert", app.screen is app.screen_stack[0]
              and config_manager.get_nixos_config_dir() == str(target))
        app._menu_choice("configs"); await p.pause(0.6)
        await p.click("#add"); await p.pause(0.4)
        await p.click("#ch-other"); await p.pause(0.5)
        two = tmp / "raspi"
        app.screen.query_one("#su-dir", Input).value = str(two)
        await p.click("#go"); await p.pause(0.5)
        await p.click("#ok"); await p.pause(1.5)
        check("neue fremde Config offen, Import ohne /etc/nixos", name(app) == "ImportSources"
              and not app.screen.query("#src-etc"), name(app))
        await p.click("#skip"); await p.pause(1.2)
        check("übersprungen: Hauptfenster, fremde Config", app.screen is app.screen_stack[0]
              and DE["cfgmgr.otherBadge"] in str(app.m("#title").render())
              and config_manager.get_nixos_config_dir() == str(two), name(app))
        check("eigene bleibt", config_manager.own_config_dir() == str(target))

        async def add_other(path):
            app._menu_choice("configs"); await p.pause(0.6)
            await p.click("#add"); await p.pause(0.4)
            await p.click("#ch-other"); await p.pause(0.5)
            app.screen.query_one("#su-dir", Input).value = str(path)
            await p.click("#go"); await p.pause(0.5)
            await p.click("#ok"); await p.pause(1.5)

        print("\nImport aus einer ZIP-Sicherung")
        import zipfile
        zdir = tmp / "zips"
        zdir.mkdir()
        zp = zdir / "sicherung.zip"
        with zipfile.ZipFile(zp, "w") as z:
            z.writestr("configuration.nix", generator.generate_configuration_nix(
                {"hostname": "auszip", "username": "nico"}))
        try:
            await add_other(tmp / "zipcfg")
            await p.click("#src-zip"); await p.pause(0.6)
            check("Dateiauswahl", name(app) == "ZipPicker", name(app))
            await browse_to(p, app, str(zdir))
            ol = app.screen.query_one("#db-list", OptionList)
            ids = [ol.get_option_at_index(i).id for i in range(ol.option_count)]
            check("ZIP in der Liste", "f:sicherung.zip" in ids, ids)
            ol.highlighted = ids.index("f:sicherung.zip"); ol.action_select()
            await p.pause(1.0)
            check("gefunden: importieren?", name(app) == "Dialog" and "configuration.nix" in texts(app.screen),
                  name(app))
            await p.click("#ok"); await p.pause(0.4)
            await p.click("#m-r"); await p.pause(2.0)
            if name(app) == "Dialog" and DE["import.backupYes"] in texts(app.screen, "Button"):
                await p.click("#ok"); await p.pause(2.0)
            check("aus der ZIP importiert", "auszip" in (tmp / "zipcfg" / "configuration.nix").read_text()
                  and app.screen is app.screen_stack[0], name(app))
        finally:
            pass

        print("\nImport aus einem Repository")
        bare = tmp / "bare.git"
        seed = tmp / "seed"
        seed.mkdir()
        (seed / "configuration.nix").write_text(generator.generate_configuration_nix(
            {"hostname": "ausrepo", "username": "nico"}), encoding="utf-8")
        for cmd in (["init", "-q", "--bare", "-b", "main", str(bare)], ):
            subprocess.run(["git", *cmd], check=True)
        for cmd in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-qm", "x"],
                    ["push", "-q", str(bare), "main"]):
            subprocess.run(["git", *cmd], cwd=seed, check=True)
        await add_other(tmp / "gitcfg")
        await p.click("#src-git"); await p.pause(0.6)
        check("Adressfenster", name(app) == "GitImportAddress", name(app))
        scr = app.screen
        scr.query_one("#ra-user", Input).value = "a@b.de"
        scr.query_one("#ra-repo", Input).value = "cfg"
        await p.pause(0.2)
        await p.click("#ok"); await p.pause(0.6)
        check("@ im Benutzer: Hinweis", name(app) == "GitImportAddress"
              and DE["git.setRemoteUserAt"] in texts(app.screen), name(app))
        scr = app.screen
        scr.query_one("#ra-platform").value = "custom"
        await p.pause(0.2)
        scr.query_one("#ra-url", Input).value = str(bare)
        await p.pause(0.2)
        check("Vorschau zeigt die Adresse", str(bare) in str(scr.query_one("#ra-preview").render()))
        await p.click("#ok"); await p.pause(4.0)
        if name(app) == "Dialog" and DE["import.backupYes"] in texts(app.screen, "Button"):
            await p.click("#ok"); await p.pause(4.0)
        for _ in range(4):
            if name(app) == "Choice":
                await p.click("#ch-cancel"); await p.pause(1.0)
            elif name(app) == "Hygiene":      # the repository brings no .gitignore
                check("danach die Startprüfungen", True)
                await p.click("#later"); await p.pause(1.0)
        check("aus dem Repository geholt", "ausrepo" in (tmp / "gitcfg" / "configuration.nix").read_text()
              and app.screen is app.screen_stack[0], name(app))


import asyncio  # noqa: E402
asyncio.run(run())
server.stop()
print("\n" + ("ALLE PRÜFUNGEN BESTANDEN" if not fails else f"FEHLGESCHLAGEN: {len(fails)}"))
sys.exit(1 if fails else 0)
