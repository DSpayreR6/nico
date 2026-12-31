"""Test: NiCo Terminal, Dateimenü in der Dateiauswahl (sidebar.js
_openEntryMenu) und Formatprüfung beim Start (core.js checkFileFormat).

Anlegen, umbenennen, löschen, hardware-configuration.nix importieren. Dazu
die Fälle, in denen Getipptes am alten Pfad wieder auftauchen könnte: die
geöffnete Datei wird umbenannt oder gelöscht, während der Text ungespeichert
ist.

Gemeinsamer Aufbau: terminal_env.py (eigene Config, eigener Server).
"""
import asyncio, os, sys  # noqa: F401
from terminal_env import CO, check, client, finish, stored, tmp, SETTINGS, cfg as CFG  # noqa: F401
from nico.terminal.app import FilePicker, NicoTerminal  # noqa: E402
from textual.widgets import Input, OptionList, TextArea  # noqa: E402

(CFG / "modules").mkdir(exist_ok=True)
A = CFG / "modules" / "alt.nix"
A.write_text("{ ... }: {\n  # alt\n}\n", encoding="utf-8")
OUT = tmp / "fremd"
SHOTS = os.environ.get("NICO_SHOTS")
OUT.mkdir()
(OUT / "hardware-configuration.nix").write_text("{ ... }: {\n  # fremde hw\n}\n", encoding="utf-8")


async def run():
    app = NicoTerminal(client)
    async with app.run_test(size=(150, 60)) as p:
        await p.pause(0.5)
        name = lambda: type(app.screen).__name__

        def node(path):
            def walk(n):
                yield n
                for c in n.children:
                    yield from walk(c)
            pick = app.m("#file-picker", FilePicker)
            return next((n for n in walk(pick.root) if n.nico_entry["path"] == path), None)

        async def menu(path, what):
            app.open_picker(path or None); await p.pause(0.3)
            if not path:
                app.m("#file-picker", FilePicker).cursor_line = 0; await p.pause(0.1)
            await p.press("m"); await p.pause(0.3)
            ol = app.screen.query_one("#pick", OptionList)
            ids = [ol.get_option_at_index(i).id for i in range(ol.option_count)]
            if what is None:
                await p.press("escape"); await p.pause(0.2)
                return ids
            ol.highlighted = ids.index(what)
            await p.press("enter"); await p.pause(0.3)
            return ids

        async def answer(text):
            app.screen.query_one("#pr-input", Input).value = text
            await p.click("#ok"); await p.pause(0.7)

        print("1. Menü")
        check("Wurzel: anlegen und importieren, nicht löschen", await menu("", None) == ["dir", "file", "hw"])
        check("Verzeichnis: alles", await menu("modules", None) == ["dir", "file", "hw", "rename", "delete"])
        check("Datei: umbenennen und löschen", await menu("modules/alt.nix", None) == ["rename", "delete"])

        app.open_picker("modules"); await p.pause(0.3)
        pick = app.m("#file-picker", FilePicker)
        await p.click("#file-picker", button=3, offset=(4, 0)); await p.pause(0.3)
        check("Rechtsklick öffnet das Menü der Zeile", name() == "PickList", name())
        await p.press("escape"); await p.pause(0.2)

        print("2. Anlegen")
        await menu("", "dir"); await answer("neu")
        if SHOTS: app.save_screenshot(f"{SHOTS}/f-picker.svg")
        check("Verzeichnis da, Cursor darauf", (CFG / "neu").is_dir()
              and app.m("#file-picker", FilePicker).cursor_node is node("neu"))
        await menu("neu", "file")
        check("Vorschlag default.nix", app.screen.query_one("#pr-input", Input).value == "default.nix")
        await answer("eins.nix")
        check("Datei da und geöffnet", (CFG / "neu" / "eins.nix").is_file()
              and app.current_file == "neu/eins.nix", app.current_file)
        while name() == "SetType":
            await p.press("escape"); await p.pause(0.3)
        await menu("neu", "file"); await answer("eins.nix")
        check("gibt es schon: bleibt, wie sie ist", app.current_file == "neu/eins.nix" and node("neu/eins.nix"))

        print("3. Umbenennen, die Datei ist offen und ungespeichert")
        await app._switch_file("modules/alt.nix"); await p.pause(0.3)
        while name() == "SetType":
            await p.press("escape"); await p.pause(0.3)
        ed = app.m("#raw-editor", TextArea)
        ed.load_text(ed.text.replace("# alt", "# getippt")); await p.pause(0.2)
        await menu("modules/alt.nix", "rename"); await answer("frisch.nix")
        N = CFG / "modules" / "frisch.nix"
        check("neuer Name mit dem Getippten", N.is_file() and "# getippt" in N.read_text(encoding="utf-8"))
        check("offen unter dem neuen Namen", app.current_file == "modules/frisch.nix", app.current_file)
        ed.load_text(ed.text.replace("# getippt", "# weiter")); await p.pause(0.2)
        app.close_picker(); await p.press("f2"); await p.pause(0.6)
        check("Speichern trifft die neue, die alte bleibt weg", not A.exists()
              and "# weiter" in N.read_text(encoding="utf-8"))
        await menu("modules", "rename"); await answer("module")
        check("Verzeichnis umbenannt: die offene Datei zieht mit",
              app.current_file == "module/frisch.nix" and (CFG / "module" / "frisch.nix").is_file(), app.current_file)

        print("4. Löschen, die Datei ist offen und ungespeichert")
        ed.load_text(ed.text.replace("# weiter", "# verloren")); await p.pause(0.2)
        await menu("module/frisch.nix", "delete")
        await p.click("#cancel"); await p.pause(0.3)
        check("Abbrechen: Datei und Text bleiben", (CFG / "module" / "frisch.nix").is_file()
              and "# verloren" in ed.text)
        await menu("module/frisch.nix", "delete"); await p.click("#ok"); await p.pause(0.7)
        check("weg, configuration.nix offen", not (CFG / "module" / "frisch.nix").exists()
              and app.current_file == "configuration.nix" and node("module/frisch.nix") is None, app.current_file)
        app.close_picker(); await p.press("f2"); await p.pause(0.6)
        check("Speichern bringt sie nicht zurück", not (CFG / "module" / "frisch.nix").exists())
        check("configuration.nix unversehrt", "# verloren" not in CO.read_text(encoding="utf-8"))

        print("5. hardware-configuration.nix importieren")
        await menu("neu", "hw")
        if SHOTS: app.save_screenshot(f"{SHOTS}/f-hw.svg")
        scr = app.screen
        check("Fenster; Suche aus: Freigabe angeboten", name() == "HardwareImport" and scr.query_one("#hi-off").display)
        check("ohne Treffer nichts zu importieren", scr.query_one("#ok").disabled)
        scr.query_one("#hi-path", Input).value = str(tmp / "gibtsnicht")
        await p.click("#check"); await p.pause(0.3)
        check("falscher Pfad: Grund", scr.query_one("#hi-status").display and not scr.found)
        scr.query_one("#hi-path", Input).value = str(OUT)
        await p.click("#check"); await p.pause(0.3)
        check("eigener Pfad: in der Liste", scr.found == [str(OUT / "hardware-configuration.nix")], scr.found)
        await p.click("#ok"); await p.pause(0.8)
        HW = CFG / "neu" / "hardware-configuration.nix"
        check("kopiert und geöffnet", "# fremde hw" in HW.read_text(encoding="utf-8")
              and app.current_file == "neu/hardware-configuration.nix", app.current_file)
        check("Freigabe nicht nebenbei erteilt", not stored(SETTINGS).get("read_host_hardware"))

    print("6. Config von einer neueren NiCo-Version")
    from nico import core
    text = CO.read_text(encoding="utf-8")
    CO.write_text(core.re.sub(r"#f\d+", "#f99", text, count=1), encoding="utf-8")
    await asyncio.sleep(10.5)        # the server keeps the format it found for 10 s
    app = NicoTerminal(client)
    async with app.run_test(size=(150, 60)) as p:
        await p.pause(1.0)
        body = " ".join(str(w.render()) for w in app.screen.query("Static"))
        check("gemeldet mit Datei und Format", type(app.screen).__name__ == "Choice"
              and "configuration.nix" in body and "99" in body, body[:200])
        await p.press("escape"); await p.pause(0.4)
        d = client.request("POST", "/api/files/create", {"parent_path": "", "name": "x", "type": "dir"})
        check("Esc = nur ansehen: Schreiben bleibt gesperrt", not (CFG / "x").exists() and d.get("error"), d)
    app = NicoTerminal(client)
    async with app.run_test(size=(150, 60)) as p:
        await p.pause(1.0)
        await p.click("#ch-proceed"); await p.pause(1.0)
        client.request("POST", "/api/files/create", {"parent_path": "", "name": "x", "type": "dir"})
        check("Trotzdem bearbeiten: freigegeben", (CFG / "x").is_dir())
        import subprocess
        log = subprocess.run(["git", "log", "-1", "--format=%s"], cwd=CFG, capture_output=True, text=True).stdout
        check("vorher ein Sicherungspunkt", "older NiCo" in log, log)

asyncio.run(run())
finish()
