"""Test: NiCo Terminal, F6 Zeitmaschine (index.html Tab 3, git.js):
System – Generationen mit je einem Zustand (läuft / nächster Start /
verwenden / erneut aktivieren), ohne Freigabe der Hinweis mit „einmal“ /
„freigeben“, Umschalten mit sudo und zurück zur Liste; Config – Vergleich
zweier Sicherungspunkte, Liste mit Wiederherstellen. Generationen und das
Umschalten sind nachgestellt (außerhalb der Config).

Gemeinsamer Aufbau: terminal_env.py (eigene Config, eigener Server).
"""
import subprocess
from terminal_env import check, client, finish, cfg as CFG  # noqa: F401
from nico.terminal.app import NicoTerminal, DE  # noqa: E402
from textual.widgets import Input  # noqa: E402

print("7i. Zeitmaschine (F6)")
real = client.request
sent = {}
GENS = {"allowed": False}


def fake_request(method, path, body=None, timeout=60):
    key = path.split("?")[0]
    if key == "/api/generations":
        return GENS
    if key in ("/api/generations/switch", "/api/sudo/acquire"):
        sent.setdefault(key, []).append(body)
        return {"success": True} if key.endswith("switch") else {"nonce": "n1"}
    if key == "/api/symlink/status":
        return {"status": "none"}
    return real(method, path, body, timeout)


client.request = fake_request

# two checkpoints of our own: the first with a marker
co = CFG / "modules" / "tm.nix"
co.parent.mkdir(exist_ok=True)
co.write_text("{ ... }: { # stand-eins\n}\n", encoding="utf-8")
subprocess.run(["git", "add", "-A"], cwd=CFG); subprocess.run(["git", "commit", "-qm", "Stand eins"], cwd=CFG)
co.write_text("{ ... }: { # stand-zwei\n}\n", encoding="utf-8")
subprocess.run(["git", "add", "-A"], cwd=CFG); subprocess.run(["git", "commit", "-qm", "Stand zwei"], cwd=CFG)


def texts(scr, sel="Static"):
    return " ".join(str(w.render()) for w in scr.query(sel))


def name(app):
    return type(app.screen).__name__


async def run():
    app = NicoTerminal(client)
    attached = []

    async def no_rebuild(from_index=0):
        attached.append(1)
    app._attach_rebuild = no_rebuild
    async with app.run_test(size=(160, 50)) as p:
        await p.pause(0.8)
        await p.press("f6"); await p.pause(0.6)
        scr = app.screen
        TM = DE["admin.tab.zeitmaschine"]
        await scr._open_rubric(TM, DE["tm.sideSystem"]); await p.pause(0.6)
        check("System: ohne Freigabe der Hinweis", DE["generations.off"] in texts(scr, "#set-fields Static"))
        GENS.update({"allowed": True, "generations": [
            {"number": 42, "running": True, "default": False, "date": "2026-12-26 10:00",
             "nixos_version": "25.11", "kernel": "6.18"},
            {"number": 41, "running": False, "default": True, "date": "2026-12-25 10:00"},
            {"number": 40, "running": False, "default": False, "date": "2026-12-24 10:00"}]})
        await p.click("#a-generations-once"); await p.pause(0.6)
        check("einmal freigegeben: im Client vermerkt", "read_host_generations" in client.read_once)
        box = texts(scr, "#set-fields Label") + texts(scr, "#set-fields Static")
        check("Zeilen mit Nummer, Version, Datum", "#42" in box and "NixOS 25.11" in box and "2026-12-24" in box)
        check("je Zeile ein Zustand", bool(scr.query("#a-generations-back42"))
              and DE["generations.stateNext"] in box and bool(scr.query("#a-generations-use40")))
        await p.click("#a-generations-use40"); await p.pause(0.5)
        check("verwenden: jetzt / ab nächstem Start", name(app) == "Choice"
              and DE["generations.modeBoot"] in texts(app.screen, "Button"))
        await p.click("#ch-boot"); await p.pause(0.4)
        check("sudo", name(app) == "SudoPrompt", name(app))
        app.screen.query_one(Input).value = "pw"
        await p.press("enter"); await p.pause(1.0)
        check("umgeschaltet: Nummer, Modus, Nonce",
              sent.get("/api/generations/switch") == [{"number": 40, "mode": "boot", "sudo_nonce": "n1",
                                                       "activate_only": False}], sent.get("/api/generations/switch"))
        check("Rebuild-Fenster lief", attached == [1])
        check("zurück in der Zeitmaschine, Seite System", name(app) == "SettingsScreen"
              and app.screen.rubric == (TM, DE["tm.sideSystem"]), (name(app), getattr(app.screen, "rubric", None)))

        scr = app.screen
        await scr._open_rubric(TM, DE["tm.sideConfig"]); await p.pause(0.8)
        box = texts(scr, "#set-fields Label")
        check("Sicherungspunkte gelistet", "Stand zwei" in box and "Stand eins" in box, box[:200])
        check("Vergleich: Von / Bis", bool(scr.query("#tm-from")) and bool(scr.query("#tm-to")))
        await p.click("#a-tmdiff"); await p.pause(0.6)
        check("Diff im Fenster", name(app) == "MarkupViewer" and "stand-" in texts(app.screen), name(app))
        await p.press("escape"); await p.pause(0.3)
        # "Stand eins" is the second row (r1)
        await p.click("#a-checkpoints-r1"); await p.pause(0.4)
        check("Wiederherstellen fragt", name(app) == "Dialog" and "Stand eins" in texts(app.screen))
        await p.click("#ok"); await p.pause(1.5)
        check("wiederhergestellt", "stand-eins" in co.read_text(), co.read_text())
        check("Einstellungen zu, Hauptfenster", app.screen is app.screen_stack[0], name(app))


import asyncio  # noqa: E402
asyncio.run(run())
finish()
