"""Test: NiCo Terminal, Nix-Brix und Dateityp wie im Web (brix.js,
preview.js ⋮-Menü als Liste unter F5): einfügen (Fehler im Dialog, der
neue öffnet sich im Editor), bearbeiten, umbenennen, verschieben,
aufteilen, deaktivieren/aktivieren, löschen mit Rückfrage; F5 im
Textmodus ohne Dateityp und Nix-Brick; Dateityp festlegen fragt beim
Öffnen einer Datei ohne Typ.

Gemeinsamer Aufbau: terminal_env.py (eigene Config, eigener Server).
"""
import asyncio, sys  # noqa: F401
from terminal_env import CO, check, client, finish, cfg as CFG  # noqa: F401
from nico.terminal.app import NicoTerminal  # noqa: E402
from textual.widgets import TextArea  # noqa: E402

print("6x. Nix-Brix und Dateityp")
(CFG / "modules").mkdir(exist_ok=True)
(CFG / "modules" / "ohnetyp.nix").write_text("{ ... }: {\n}\n", encoding="utf-8")


def text():
    return CO.read_text(encoding="utf-8")


async def menu(app, p, oid):
    app.action_tools(); await p.pause(0.3)
    ids = [o.id for o in app.screen.query_one("#menu")._options]
    if oid not in ids:
        await p.press("escape"); await p.pause(0.2)
        return ids
    app.screen.dismiss(oid); await p.pause(0.5)
    return ids


async def pick(app, p, oid):
    lst = app.screen.query_one("#pick")
    lst.highlighted = [o.id for o in lst._options].index(oid)
    await p.press("enter"); await p.pause(0.5)


async def run():
    app = NicoTerminal(client)
    async with app.run_test(size=(150, 60)) as p:
        await p.pause(0.5)
        await menu(app, p, "brixinsert")
        check("Einfügen: Dialog", type(app.screen).__name__ == "BrickInsert")
        await p.press(*"ä"); await p.press("enter"); await p.pause(0.3)
        check("ungültiger Name: Fehler im Dialog", type(app.screen).__name__ == "BrickInsert"
              and "nur a–z" in str(app.screen.query_one("#bi-error").render()))
        app.screen.query_one("#bi-name").value = "meinbrick"
        await p.press("enter"); await p.pause(0.8)
        check("eingefügt, in der Datei", "<brick: TAIL / #1 meinbrick>" in text(), text()[-200:])
        check("… und gleich im Editor", type(app.screen).__name__ == "BrickEdit")
        app.screen.query_one("#be-text", TextArea).load_text("services.foo.enable = true;")
        await p.click("#ok"); await p.pause(0.6)
        check("bearbeitet", "services.foo.enable = true;" in text())
        check("Vorschau zeigt den Brick", "meinbrick" in app.code_text)

        await menu(app, p, "brix")
        await pick(app, p, "meinbrick")
        acts = [o.id for o in app.screen.query_one("#pick")._options]
        check("Aktionen wie das ⋮-Menü", acts == ["edit", "rename", "move", "split", "adopt",
                                                   "toggle", "delete"], acts)
        await pick(app, p, "rename")
        app.screen.query_one("#bn-value").value = "neuername"
        await p.press("enter"); await p.pause(0.6)
        check("umbenannt", "neuername>" in text() and "meinbrick" not in text())

        await menu(app, p, "brix"); await pick(app, p, "neuername"); await pick(app, p, "toggle")
        check("deaktiviert (auskommentiert)", "# services.foo.enable = true;" in text()
              or "#services.foo.enable" in text(), text()[-200:])
        await menu(app, p, "brix"); await pick(app, p, "neuername")
        acts = [o.id for o in app.screen.query_one("#pick")._options]
        check("deaktiviert: kein „Ins Panel übernehmen“", "adopt" not in acts, acts)
        await pick(app, p, "toggle")
        check("wieder aktiv", "\n  services.foo.enable = true;" in text()
              or "\nservices.foo.enable = true;" in text(), text()[-200:])

        await menu(app, p, "brix"); await pick(app, p, "neuername"); await pick(app, p, "move")
        check("Verschieben: Dialog mit Bereich TAIL", type(app.screen).__name__ == "BrickMove"
              and app.screen.query_one("#bm-section").value == "TAIL")
        app.screen.query_one("#bm-section").value = "NETW"
        await p.click("#ok"); await p.pause(0.6)
        check("verschoben nach NETW", "<brick: NETW / #1 neuername>" in text(), text()[-300:])

        await menu(app, p, "brix"); await pick(app, p, "neuername"); await pick(app, p, "delete")
        check("Löschen fragt", type(app.screen).__name__ == "Dialog")
        await p.click("#ok"); await p.pause(0.6)
        check("gelöscht", "neuername" not in text())

        # text mode: F5 without file type and Nix-Brick
        sw = app.query_one("#panel-toggle"); sw.value = False; await p.pause(1.0)
        ids = await menu(app, p, "nothing")
        check("Textmodus: F5 ohne Dateityp und Nix-Brick", "settype" not in ids
              and "brixinsert" not in ids and "brix" not in ids, ids)

        # an untyped file asks for its type when opened from the file list
        app.run_worker(app._switch_file("modules/ohnetyp.nix")); await p.pause(0.8)
        if type(app.screen).__name__ == "SetType":
            check("Datei ohne Typ: Frage nach dem Typ", True)
            lst = app.screen.query_one("#st-list")
            lst.highlighted = 3                    # mo
            await p.press("enter"); await p.pause(0.6)
            check("Typ gesetzt (mo)", "# nico-version: mo#" in
                  (CFG / "modules" / "ohnetyp.nix").read_text(encoding="utf-8"))
        else:
            check("Datei ohne Typ: Frage nach dem Typ", app.file_type is not None,
                  ("schon typisiert", app.file_type))

asyncio.run(run())
finish()
