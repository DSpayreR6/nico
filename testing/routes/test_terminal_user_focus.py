"""Test: NiCo Terminal, Benutzer anlegen in der Textkonsole, 80x25 (Martin,
2026-12-30, Server ohne Desktop): Der Cursor stand unsichtbar im Namensfeld
der zugeklappten Karte, Tippen benannte den vorhandenen Benutzer um; die
übrigen Felder (Gruppe wheel) waren nicht zu finden.

  1. Beim Betreten steht der Cursor auf der Kartenzeile, mit Hinweis; Tippen
     ändert nichts; Enter klappt auf, Enter im Feld geht weiter
  2. Passwort als Hash: beim Tippen steht die Zeile mit Hinweis in der
     Vorschau, beim Verlassen des Feldes der Hash – nie das Passwort
  3. ohne Namen sagt die Karte, warum im Code nichts steht
  4. Rebuild-Fenster: Zahlen und Ausgabezeile liegen im sichtbaren Bereich

Gemeinsamer Aufbau: terminal_env.py (eigene Config, eigener Server).
"""
import asyncio, os, time
os.environ["NICO_CONSOLE"] = "1"
from terminal_env import CO, check, client, finish  # noqa: E402
from nico.terminal.app import NicoTerminal, PW_PENDING, RebuildRunning, T  # noqa: E402


class Fake:
    """The real client, only load and events are made up."""
    def __getattr__(self, name):
        return getattr(client, name)

    def request(self, method, path, *a, **k):
        if path == "/api/rebuild/load":
            return {"cpu": 50, "ram": 40, "swap": 3}
        return client.request(method, path, *a, **k)

    def events(self, start):
        yield {"type": "progress", "done": 3, "total": 12}
        yield {"type": "output", "line": "copying path x"}
        time.sleep(2)
        yield {"type": "eof"}


async def run():
    app = NicoTerminal(client)
    names = lambda: [u["username"] for u in app.values["users"]]
    async with app.run_test(size=(80, 25)) as p:
        await p.pause(0.5)
        tree = app.query_one("#chapters")
        node = next(n for n in tree.root.children if str(n.label) == "Benutzer")
        node.expand(); await p.pause(0.2)
        tree.select_node(node.children[0]); await p.pause(0.6)
        print("1. Cursor")
        check("Cursor auf der Kartenzeile, sichtbar", type(app.focused).__name__ == "CollapsibleTitle"
              and app.focused.region.height > 0, app.focused)
        check("Hinweis: Enter klappt auf", T["term.hintCard"] in str(app.query_one("#info").render()))
        await p.press(*"anna"); await p.pause(0.3)
        check("Tippen benennt niemanden um", names() == ["nico"], names())
        await p.press("enter"); await p.pause(0.4)
        check("Enter: Karte offen", not app.query_one("#us-card-0").collapsed)
        app.query_one("#us-username-0").focus(); await p.pause(0.2)
        await p.press("enter"); await p.pause(0.2)
        check("Enter im Feld: weiter", app.focused.id == "us-description-0", app.focused)

        print("2. Passwort")
        app.query_one("#us-haspw-0").value = True; await p.pause(0.3)
        app.query_one("#us-initial_password-0").focus(); await p.pause(0.2)
        await p.press(*"geheim"); await p.pause(0.4)
        check("beim Tippen: Zeile mit Hinweis",
              f'initialHashedPassword = "…";  # {T["field.userPassPending"]}' in app.code_text, app.code_text)
        check("weder Passwort noch Platzhalter", "geheim" not in app.code_text
              and PW_PENDING not in app.code_text)
        check("… und nicht in dem, was gespeichert würde", PW_PENDING not in str(app._form_out())
              and "geheim" not in str(app._form_out()))
        await p.press("tab"); await p.pause(0.8)
        check("verlassen: Hash in der Vorschau", 'initialHashedPassword = "$y$' in app.code_text, app.code_text)
        pw = app.query_one("#us-initial_password-0")
        check("Feld leer, „gesetzt“", pw.value == "" and pw.placeholder == T["field.userPassSet"])
        check("Hash beim Benutzer", app.values["users"][0]["hashed_password"].startswith("$y$"))

        print("3. Ohne Namen")
        check("mit Namen kein Hinweis", not app.query_one("#us-noname-0").display)
        app.query_one("#us-username-0").value = ""; await p.pause(0.3)
        check("ohne Namen: Hinweis", app.query_one("#us-noname-0").display)

        print("4. Rebuild-Fenster")
        scr = RebuildRunning(Fake()); app.push_screen(scr); await p.pause(1.2)
        for sel, want in (("#rr-progress", "3 von 12 gebaut"), ("#rr-line", "copying path x")):
            w = scr.query_one(sel)
            check(f"{sel} sichtbar", want in str(w.render()) and w.region.bottom <= 25, w.region)
        await p.pause(1.5)
    check("Datei unberührt", "geheim" not in CO.read_text(encoding="utf-8"))

asyncio.run(run())
finish()
