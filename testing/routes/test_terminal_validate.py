"""Test: NiCo Terminal, F4 „Prüfen (Validator)“ wie im Web (admin.js
runValidation/_showValidationResults): speichert vorher, zeigt die
Befunde des Servers als „Hinweis N von M“ im Wortlaut der Sprachdatei,
Lese-Freigabe einmal/immer an host_read_off, Fehlschlag ist kein
„alles in Ordnung“.

Gemeinsamer Aufbau: terminal_env.py (eigene Config, eigener Server).
"""
import asyncio, json, sys  # noqa: F401
from terminal_env import CO, check, client, finish, cfg as CFG  # noqa: F401
from nico.terminal.app import NicoTerminal, DE  # noqa: E402

print("7a. Validator")


async def run():
    app = NicoTerminal(client)
    async with app.run_test(size=(150, 60)) as p:
        await p.pause(0.5)
        app.values["hostname"] = "vorpruefung"
        app._menu_choice("validate"); await p.pause(2.0)
        check("vorher gespeichert", 'networking.hostName = "vorpruefung"' in
              CO.read_text(encoding="utf-8"))
        scr = app.screen
        check("Ergebnisfenster", type(scr).__name__ == "ValidationResults", type(scr).__name__)
        server = client.request("POST", "/api/validate", {"host": None})["findings"]
        n = len(server)
        cards = [str(c.query_one("Static").render()) for c in scr.query(".vr-card")]
        check("je Befund eine Karte", len(cards) == n, (len(cards), n))
        check("Zähler wie im Web", cards and DE["admin.validation.findingCounter"]
              .replace("{0}", "1").replace("{1}", str(n)) in cards[0])
        users = [c for c in cards if "martin" in c and "Config-Datei" in c]
        check("Text aus der Sprachdatei", bool(users), cards[:2])
        btn = scr.query("#vr-body Button")
        once = [b for b in btn if b.id and b.id.startswith("once-")]
        check("host_read_off: Einmal/Immer erlauben", bool(once))
        if once:
            scr.query_one("#vr-body").scroll_to_widget(once[0], animate=False)
            await p.pause(0.2)
            await p.click(f"#{once[0].id}"); await p.pause(0.4)
            check("einmal erlaubt (Kopfzeile)", "read_host_validator" in client.read_once)
            check("Hinweis statt Knöpfe", DE["hostRead.releasedOnce"] in
                  " ".join(str(s.render()) for s in scr.query(".hint")))
        check("Schließen sichtbar", await p.click("#cancel")); await p.pause(0.3)
        check("geschlossen", type(app.screen).__name__ != "ValidationResults")

        # a failed check is not "all fine"
        orig = client.request
        client.request = lambda *a, **k: {"error": "ERR_READ_FAILED"}
        app._menu_choice("validate"); await p.pause(1.0)
        client.request = orig
        body = " ".join(str(s.render()) for s in app.screen.query(".dialog-body"))
        check("Fehlschlag: eigene Meldung", "kein Ergebnis" in body, body)



async def small():
    app = NicoTerminal(client)
    async with app.run_test(size=(100, 26)) as p:
        await p.pause(0.5)
        app._menu_choice("validate"); await p.pause(2.0)
        check("kleines Fenster: Schließen erreichbar", await p.click("#cancel"))

asyncio.run(run())
asyncio.run(small())
finish()
