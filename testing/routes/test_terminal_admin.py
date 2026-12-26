"""Test: NiCo Terminal, F6 Administration (index.html Tab 2): ZIP
exportieren und importieren, Import aus einem Verzeichnis, Programm-
einstellungen exportieren und importieren, Config verschieben, Config aus
NiCo lösen. Alles in Wegwerf-Verzeichnissen.

Gemeinsamer Aufbau: terminal_env.py (eigene Config, eigener Server).
"""
import pathlib, zipfile  # noqa: E401
from terminal_env import check, client, finish, cfg as CFG, tmp, SETTINGS, stored  # noqa: F401
from nico import config_manager, generator  # noqa: E402
from nico.terminal.app import NicoTerminal, DE  # noqa: E402
from textual.widgets import Input, OptionList  # noqa: E402

print("7h. Administration (F6)")
real = client.request


def fake_request(method, path, body=None, timeout=60):
    if path.split("?")[0] == "/api/symlink/status":
        return {"status": "none"}
    return real(method, path, body, timeout)


client.request = fake_request
out = tmp / "ablage"
out.mkdir()
src = tmp / "stick"
src.mkdir()
(src / "configuration.nix").write_text(generator.generate_configuration_nix(
    {"hostname": "vomstick", "username": "nico"}), encoding="utf-8")


def texts(scr, sel="Static"):
    return " ".join(str(w.render()) for w in scr.query(sel))


def name(app):
    return type(app.screen).__name__


async def browse_to(p, app, path):
    scr = app.screen
    while True:
        ol = scr.query_one("#db-list", OptionList)
        if not ol.option_count or ol.get_option_at_index(0).id != "..":
            break
        ol.highlighted = 0; ol.action_select(); await p.pause(0.15)
    for part in pathlib.Path(path).parts[1:]:
        ol = scr.query_one("#db-list", OptionList)
        ids = [ol.get_option_at_index(i).id for i in range(ol.option_count)]
        ol.highlighted = ids.index("d:" + part); ol.action_select(); await p.pause(0.15)


async def run():
    app = NicoTerminal(client)
    async with app.run_test(size=(160, 50)) as p:
        await p.pause(0.8)
        await p.press("f6"); await p.pause(0.6)
        scr = app.screen
        tree = scr.query_one("#set-tree")

        async def rubric(key):
            def walk(n):
                yield n
                for c in n.children:
                    yield from walk(c)
            node = next(n for n in walk(tree.root) if n.data == (DE["admin.tab.administration"], DE[key]))
            tree.select_node(node); await p.pause(0.6)

        await rubric("admin.adm.transferTitle")
        check("vier Zeilen", all(scr.query(f"#{w}") for w in
                                 ("a-zip-export", "a-zip-import", "a-dirimport", "a-gitimport", "a-move")))
        await p.click("#a-zip-export"); await p.pause(0.8)
        if name(app) == "ExportExtras":
            check("weitere Dateien: keine vorausgewählt", not app.screen.query_one("#ex-list").selected)
            await p.click("#ok"); await p.pause(0.5)
        check("Ordnerauswahl", name(app) == "DirBrowser", name(app))
        await browse_to(p, app, str(out))
        await p.click("#ok"); await p.pause(1.5)
        zips = list(out.glob("*.zip"))
        check("ZIP gespeichert", len(zips) == 1, list(out.iterdir()))
        if zips:
            check("ZIP enthält configuration.nix",
                  any(n.endswith("configuration.nix") for n in zipfile.ZipFile(zips[0]).namelist()))

        await p.click("#a-dirimport"); await p.pause(0.5)
        check("Verzeichnis-Import: Pfad vorbelegt /etc/nixos",
              app.screen.query_one("#di-path", Input).value == "/etc/nixos", name(app))
        app.screen.query_one("#di-path", Input).value = str(tmp / "gibtsnicht")
        await p.click("#ok"); await p.pause(0.8)
        await p.click("#m-r"); await p.pause(1.0)
        if name(app) == "Dialog" and DE["import.backupYes"] in texts(app.screen, "Button"):
            await p.click("#ok"); await p.pause(1.0)
        check("falscher Pfad: zurück mit Meldung", name(app) == "DirImport"
              and "gibtsnicht" in app.screen.query_one("#di-path", Input).value
              and len(app.screen.query("Static")) >= 4, name(app))
        app.screen.query_one("#di-path", Input).value = str(src)
        await p.click("#ok"); await p.pause(0.8)
        check("Bearbeitungsart", name(app) == "ImportMode", name(app))
        await p.click("#m-p"); await p.pause(1.5)
        if name(app) == "Dialog" and DE["import.backupYes"] in texts(app.screen, "Button"):
            await p.click("#ok"); await p.pause(1.5)
        check("importiert, Einstellungen bleiben offen", "vomstick" in (CFG / "configuration.nix").read_text()
              and app.screen is scr, name(app))
        check("Formular neu geladen", app.values.get("hostname") == "vomstick", app.values.get("hostname"))

        await rubric("admin.adm.settingsTitle")
        config_manager.save_app_settings({"hidden_sections": ["FONT", "VIRT"]})
        await p.click("#a-appsettings-export"); await p.pause(0.5)
        await browse_to(p, app, str(out))
        await p.click("#ok"); await p.pause(1.0)
        js = list(out.glob("*.json"))
        check("Einstellungen als JSON gespeichert", len(js) == 1, list(out.iterdir()))
        config_manager.save_app_settings({"hidden_sections": []})
        await p.click("#a-appsettings-import"); await p.pause(0.5)
        check("Dateiauswahl für JSON", name(app) == "ZipPicker", name(app))
        await browse_to(p, app, str(out))
        ol = app.screen.query_one("#db-list", OptionList)
        ids = [ol.get_option_at_index(i).id for i in range(ol.option_count)]
        check("nur JSON, keine ZIP", any(i.startswith("f:") and i.endswith(".json") for i in ids)
              and not any(i.endswith(".zip") for i in ids), ids)
        ol.highlighted = next(i for i, x in enumerate(ids) if x.endswith(".json")); ol.action_select()
        await p.pause(0.5)
        check("übernehmen?", name(app) == "Dialog" and DE["admin.settingsImportYes"] in texts(app.screen, "Button"))
        await p.click("#ok"); await p.pause(1.5)
        check("übernommen", stored(SETTINGS).get("hidden_sections") == ["FONT", "VIRT"],
              stored(SETTINGS).get("hidden_sections"))
        check("Sitzung neu: Hauptfenster", app.screen is app.screen_stack[0], name(app))

        print("\nVerschieben")
        await p.press("f6"); await p.pause(0.6)
        scr = app.screen
        tree = scr.query_one("#set-tree")
        await rubric("admin.adm.transferTitle")
        target = tmp / "neuer-ort"
        await p.click("#a-move"); await p.pause(0.5)
        check("Verschieben: jetziger Ort steht da", name(app) == "MoveTarget" and str(CFG) in texts(app.screen))
        app.screen.query_one("#mv-target", Input).value = str(target)
        await p.click("#ok"); await p.pause(0.4)
        check("Rückfrage", name(app) == "Dialog" and str(target) in texts(app.screen))
        await p.click("#ok"); await p.pause(2.5)
        if name(app) == "Choice" and DE["leftOut.proceed"] in texts(app.screen, "Button"):
            await p.click("#ch-ok"); await p.pause(2.5)
        check("danach: welche Config?", name(app) == "Choice" and DE["admin.adm.moveUseNew"]
              in texts(app.screen, "Button"), name(app))
        await p.click("#ch-new"); await p.pause(2.0)
        check("neuer Ort aktiv", config_manager.get_nixos_config_dir() == str(target)
              and (target / "configuration.nix").is_file() and not CFG.exists())
        check("Sitzung neu", app.screen is app.screen_stack[0], name(app))

        print("\nAus NiCo lösen")
        await p.press("f6"); await p.pause(0.6)
        scr = app.screen
        tree = scr.query_one("#set-tree")
        await rubric("admin.detachTitle")
        await p.click("#a-detach"); await p.pause(0.4)
        check("Rückfrage", name(app) == "Dialog")
        await p.click("#ok"); await p.pause(2.5)
        if name(app) == "Choice" and DE["leftOut.proceed"] in texts(app.screen, "Button"):
            await p.click("#ch-ok"); await p.pause(2.5)
        check("gelöst: Startassistent", name(app) == "Setup", name(app))
        check("kein Config-Pfad mehr", not config_manager.get_nixos_config_dir())


import asyncio  # noqa: E402
asyncio.run(run())
finish()
