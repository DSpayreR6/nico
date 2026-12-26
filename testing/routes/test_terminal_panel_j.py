"""Test: NiCo Terminal, Datei von außen geändert beim Öffnen wie im Web
(save.js resolveOutside, Fall A): vor der Antwort kein Formular; „Unter-
schiede ansehen“; „Im Textmodus öffnen“ setzt #r und zeigt den Text;
„Umbauen“ baut die Datei für das Panel um und zeigt das Formular; im
Textmodus nur der Hinweis (showOutsideNotice).

Gemeinsamer Aufbau: terminal_env.py (eigene Config, eigener Server).
"""
import asyncio, sys  # noqa: F401
from terminal_env import CO, check, client, finish  # noqa: F401
from nico.terminal.app import NicoTerminal  # noqa: E402

print("6u. Von außen geändert beim Öffnen")
GOOD = CO.read_text(encoding="utf-8")
OUTSIDE = GOOD.replace("{\n", "{\n  # von Hand dazu\n", 1)


async def run():
    app = NicoTerminal(client)
    async with app.run_test(size=(150, 60)) as p:
        await p.pause(0.5)
        CO.write_text(OUTSIDE, encoding="utf-8")
        app._open_file("configuration.nix"); await p.pause(0.4)
        check("Frage „umbauen?“", type(app.screen).__name__ == "Restructure",
              type(app.screen).__name__)
        check("vorher kein Formular", app.form is None)
        await p.click("#diff"); await p.pause(0.5)
        diff = str(app.screen.query_one("#rs-diff-text").render())
        check("Unterschiede: die Zeile von Hand", "von Hand dazu" in diff, diff[:120])
        await p.click("#raw"); await p.pause(0.6)
        text = CO.read_text(encoding="utf-8")
        check("Im Textmodus öffnen: #r gesetzt, Inhalt bleibt",
              "#r#" in text.splitlines()[1] and "# von Hand dazu" in text, text.splitlines()[1])
        check("… Editor statt Formular", app.form is None and app.raw is not None)

        # text mode + changed outside: only the notice, once
        CO.write_text(CO.read_text(encoding="utf-8").replace("von Hand dazu", "nochmal"),
                      encoding="utf-8")
        app._open_file("configuration.nix"); await p.pause(0.4)
        body = " ".join(str(w.render()) for w in app.screen.query("Static"))
        check("Textmodus: nur der Hinweis", type(app.screen).__name__ == "Dialog"
              and "Textmodus zeigt sie" in body, type(app.screen).__name__)
        await p.click("#ok"); await p.pause(0.3)
        check("… und der Text im Editor", app.raw is not None and "nochmal" in
              app.query_one("#raw-editor").text)

        # restructure
        CO.write_text(OUTSIDE, encoding="utf-8")
        app._open_file("configuration.nix"); await p.pause(0.4)
        await p.click("#ok"); await p.pause(1.0)
        text = CO.read_text(encoding="utf-8")
        check("Umbauen: Formular da", app.form is not None and app.raw is None)
        check("… Kommentar im Nix-Brick imported-notes", "von Hand dazu" in text
              and "imported-notes" in text, [l for l in text.splitlines() if "brick" in l][:3])

asyncio.run(run())
finish()
