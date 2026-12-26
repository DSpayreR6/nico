"""Test: NiCo Terminal, Schalter Panel/Text je Datei wie im Web
(sidebar.js panel-toggle): Panel → Text speichert vorher (geänderte
Felder landen in der Datei, #r gesetzt); Text → Panel speichert den Text,
fragt „umbauen?“, wenn das Panel die Datei anders schriebe – „Im
Textmodus bleiben“ lässt alles, „Umbauen“ zeigt das Formular; ohne
Unterschied direkt zurück. Kein Schalter bei Dateien ohne Panel.

Gemeinsamer Aufbau: terminal_env.py (eigene Config, eigener Server).
"""
import asyncio, sys  # noqa: F401
from terminal_env import CO, check, client, finish, cfg as CFG  # noqa: F401
from nico.terminal.app import NicoTerminal  # noqa: E402
from textual.widgets import TextArea  # noqa: E402

print("6v. Schalter Panel/Text")
(CFG / "modules").mkdir(exist_ok=True)
(CFG / "modules" / "extra.nix").write_text("{ ... }: {\n}\n", encoding="utf-8")


def flag():
    return CO.read_text(encoding="utf-8").splitlines()[1]


async def run():
    app = NicoTerminal(client)
    async with app.run_test(size=(150, 60)) as p:
        await p.pause(0.5)
        sw = app.query_one("#panel-toggle")
        check("configuration.nix: Schalter da, auf Panel",
              app.query_one("#panel-row").display and sw.value)
        tree = app.query_one("#chapters")
        tree.select_node(next(n for n in tree.root.children
                              if str(n.label) == "System").children[0]); await p.pause(0.5)
        app.query_one("#f-hostname").value = "umschalt"; await p.pause(0.3)
        sw.value = False; await p.pause(1.0)
        text = CO.read_text(encoding="utf-8")
        check("Panel → Text: Feld erst gespeichert", 'networking.hostName = "umschalt"' in text)
        check("… #r gesetzt, Texteditor", "#r#" in flag() and app.raw is not None
              and app.form is None, flag())
        check("… Hinweis mit Quelle „in Datei gesetzt“", "in Datei gesetzt" in
              " ".join(str(w.render()) for w in app.query("#fields Static")))

        # text → panel without a difference: straight back
        sw = app.query_one("#panel-toggle")
        sw.value = True; await p.pause(1.0)
        check("Text → Panel ohne Unterschied: Formular, #p", app.form is not None
              and "#p#" in flag(), flag())

        # text → panel with an unsaved edit the panel would rewrite
        sw.value = False; await p.pause(1.0)
        ed = app.query_one("#raw-editor", TextArea)
        ed.load_text(ed.text.replace("{\n", "{\n  # Notiz im Text\n", 1)); await p.pause(0.2)
        sw.value = True; await p.pause(1.0)
        check("Text → Panel: Text gespeichert, Frage „umbauen?“",
              "# Notiz im Text" in CO.read_text(encoding="utf-8")
              and type(app.screen).__name__ == "Restructure", type(app.screen).__name__)
        check("… Knopf „Im Textmodus bleiben“", "bleiben" in
              str(app.screen.query_one("#raw").label))
        await p.click("#raw"); await p.pause(0.6)
        check("Im Textmodus bleiben: Text, Schalter wieder auf Text", app.raw is not None
              and not app.query_one("#panel-toggle").value and "#r#" in flag())
        app.query_one("#panel-toggle").value = True; await p.pause(1.0)
        await p.click("#ok"); await p.pause(1.2)
        text = CO.read_text(encoding="utf-8")
        check("Umbauen: Formular, Notiz im Nix-Brick", app.form is not None and "#p#" in flag()
              and "imported-notes" in text and "Notiz im Text" in text, flag())

        app._open_file("modules/extra.nix"); await p.pause(0.4)
        check("Datei ohne Panel: kein Schalter", not app.query_one("#panel-row").display)

asyncio.run(run())
finish()
