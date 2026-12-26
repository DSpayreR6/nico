"""Test: NiCo Terminal, F4 „Rebuild“ (rebuild.js _rebuildFlow, mit der
Abweichung von Martin 2026-12-26: kein Monitor-Fenster, unten eine
Trennzeile und die laufende Ausgabezeile, gesperrt; danach das
Ergebnisfenster und die Zusammenfassung).

Der Bau selbst (sudo nixos-rebuild) ist nachgestellt: /api/rebuild/start,
precheck, summary und der Ereignisstrom kommen aus dem Test, alles davor
(Optionen, Speichern, Validator-Tor) vom echten Server.

Gemeinsamer Aufbau: terminal_env.py (eigene Config, eigener Server).
"""
import asyncio, time, sys  # noqa: F401
from terminal_env import CO, check, client, finish, cfg as CFG  # noqa: F401
from nico.terminal.app import NicoTerminal, T  # noqa: E402
from textual.widgets import Switch  # noqa: E402

print("7b. Rebuild")
real = client.request
FAKE = {}
sent = {}


def fake_request(method, path, body=None, timeout=60):
    key = path.split("?")[0]
    if key in FAKE:
        sent[key] = body
        v = FAKE[key]
        return v(body) if callable(v) else v
    return real(method, path, body, timeout)


client.request = fake_request
EVENTS = []


def fake_events(from_index=0):
    for ev in EVENTS:
        if ev == "pause":
            time.sleep(2.0)
            continue
        yield ev


client.events = fake_events
FAKE.update({
    "/api/rebuild/precheck": {"ok": True, "fetch_mib": 5,
                              "heavy": [{"name": "bambu-studio", "version": "2.0"}]},
    "/api/sudo/acquire": {"nonce": "n1"},
    "/api/rebuild/start": {"success": True},
    "/api/rebuild/ack": {"success": True},
    "/api/rebuild/summary": {"available": True, "job_id": "j1", "mode": "switch",
                             "duration": 75, "downloaded": 3 * 1024 * 1024, "built": [],
                             "versions": {"system": [], "rest": [],
                                          "mine": [{"name": "firefox", "before": "1",
                                                    "after": "2"}]}},
})


def texts(scr, sel="Static"):
    return " ".join(str(w.render()) for w in scr.query(sel))


async def run():
    app = NicoTerminal(client)
    async with app.run_test(size=(150, 50)) as p:
        await p.pause(0.5)
        app.values["hostname"] = "baubar"
        EVENTS[:] = [{"type": "output", "line": "building the system configuration..."},
                     {"type": "output", "line": "these 3 derivations will be built:"},
                     "pause",
                     {"type": "done", "success": True, "log_written": True, "log_name": "x"}]
        app._menu_choice("rebuild"); await p.pause(1.0)
        scr = app.screen
        check("Optionen", type(scr).__name__ == "RebuildOptions", type(scr).__name__)
        cmd = str(scr.query_one("#rbo-cmd").render())
        check("Befehlszeile wie im Web", f"sudo nixos-rebuild switch -I nixos-config={CFG}/configuration.nix"
              in cmd, cmd)
        check("ohne Flake: Flake-Update aus", scr.query_one("#rbo-flake", Switch).disabled)
        scr.query_one("#rbo-safe", Switch).value = True; await p.pause(0.3)
        check("abgesichert: Grenzen in der Befehlszeile", "--max-jobs" in
              str(scr.query_one("#rbo-cmd").render()))
        check("abgesichert: Zeile „Grenzen“", scr.query_one("#rbo-safe-line").display)
        await p.click("#ok"); await p.pause(2.5)
        check("vorher gespeichert", 'networking.hostName = "baubar"' in CO.read_text(encoding="utf-8"))
        scr = app.screen
        check("Validator-Tor bei rotem Befund", type(scr).__name__ == "ValidationResults"
              and scr.gate, type(scr).__name__)
        check("Tor: Hinweis oben", "Rebuild wurde deshalb nicht gestartet" in texts(scr, ".vr-notice"))
        scr.query_one("#vr-body").scroll_end(animate=False); await p.pause(0.2)
        await p.click("#force"); await p.pause(1.0)
        scr = app.screen
        check("Vorschau: Pakete werden kompiliert", type(scr).__name__ == "HeavyPackages",
              type(scr).__name__)
        check("… mit Paket", "bambu-studio" in texts(scr))
        await p.click("#go"); await p.pause(0.5)
        check("sudo-Passwort", type(app.screen).__name__ == "SudoPrompt")
        await p.press(*"geheim"); await p.press("enter"); await p.pause(0.6)
        check("Passwort an den Server", sent.get("/api/sudo/acquire") == {"password": "geheim"})
        st = sent.get("/api/rebuild/start") or {}
        check("Start mit Nonce, Modus, Grenzen, Vorschau-MiB", st.get("sudo_nonce") == "n1"
              and st.get("mode") == "switch" and st.get("safe_mode") is True
              and st.get("prefetch_mib") == 5, st)
        scr = app.screen
        check("gesperrt: Ausgabezeile unten", type(scr).__name__ == "RebuildRunning",
              type(scr).__name__)
        check("Trennzeile", "Ausgabe NixOS-Rebuild" in str(scr.query_one("#rr-sep").render()))
        check("letzte Ausgabezeile", "derivations will be built" in
              str(scr.query_one("#rr-line").render()))
        app.action_save(); await p.pause(0.2)
        check("gesperrt: F2 tut nichts", type(app.screen).__name__ == "RebuildRunning")
        await p.pause(2.5)
        scr = app.screen
        check("Ergebnisfenster", type(scr).__name__ == "RebuildResult", type(scr).__name__)
        check("Erfolg", T["rebuild.success"] in str(scr.query_one("#rs-line").render()))
        check("Log öffnen sichtbar", scr.query_one("#log").display)
        check("Sicherungspunkt-Knopf (Git mit Remote)", scr.query_one("#push").display
              and str(scr.query_one("#push").label) == T["rebuild.commitPush"])
        # copying the log: Ctrl+A, Ctrl+C reaches the desktop clipboard
        import nico.terminal.app as appmod
        copied = []
        appmod.system_clipboard = lambda text: copied.append(text) or True
        orig_text = client.text
        client.text = lambda path: (200, "zeile eins\nerror: zwei\n")
        await p.click("#log"); await p.pause(0.5)
        check("Log öffnen: Text", type(app.screen).__name__ == "TextViewer")
        await p.press("ctrl+a"); await p.press("ctrl+c"); await p.pause(0.3)
        check("Log kopiert (Zwischenablage des Desktops)", copied == ["zeile eins\nerror: zwei\n"],
              copied)
        await p.press("escape"); await p.pause(0.3)
        client.text = orig_text
        # upload refused (another machine uploaded): combine and upload
        FAKE["/api/git/commit-push"] = {"success": False, "error_code": "NOT_FAST_FORWARD",
                                        "message": "! [rejected] main -> main (fetch first)"}
        FAKE["/api/git/merge-remote"] = {"success": True, "info": {
            "remote": "origin/main", "files": ["hosts/milet.nix"],
            "commits": [{"hash": "abc1234", "message": "milet: thales",
                         "date": "2026-12-26 15:50", "author": "m"}]}}
        await p.click("#push"); await p.pause(0.6)
        check("abgelehnt: Fenster mit Zusammenführen und hochladen",
              type(app.screen).__name__ == "PushError" and bool(app.screen.query("#merge")),
              type(app.screen).__name__)
        check("… Text aus der Sprachdatei", T["git.pushErr.NOT_FAST_FORWARD"] in texts(app.screen))
        await p.click("#merge"); await p.pause(0.8)
        check("zusammengeführt mit push", sent.get("/api/git/merge-remote") == {"push": True})
        check("Zusammenfassung", type(app.screen).__name__ == "RebuildSummary",
              type(app.screen).__name__)
        check("… mit Programm und Dauer", "firefox" in texts(app.screen)
              and "1 min 15 s" in texts(app.screen))
        await p.click("#close"); await p.pause(0.6)
        check("danach: was hereinkam", type(app.screen).__name__ == "TransferInfo"
              and "milet: thales" in texts(app.screen), type(app.screen).__name__)
        await p.click("#ok"); await p.pause(0.6)
        check("danach Hauptfenster", type(app.screen).__name__ == "Screen"
              or app.screen is app.screen_stack[0])

        # failed build: plain words, error lines, failed units, validator button
        FAKE["/api/rebuild/precheck"] = {"skipped": True}
        EVENTS[:] = [{"type": "output", "line": "error: undefined variable 'foo'"},
                     {"type": "done", "success": False,
                      "explain": [{"code": "undefined_variable", "data": {"name": "foo"},
                                   "file": "configuration.nix", "line": 3,
                                   "msg": "undefined variable 'foo'"}],
                      "error_lines": ["error: undefined variable 'foo'"],
                      "failed_units": [{"unit": "x.service", "description": "X"}]}]
        app._menu_choice("rebuild"); await p.pause(1.0)
        await p.click("#ok"); await p.pause(2.5)
        if type(app.screen).__name__ == "ValidationResults":
            app.screen.dismiss(True); await p.pause(1.0)
        await p.press(*"x"); await p.press("enter"); await p.pause(1.5)
        scr = app.screen
        check("Fehlschlag: Ergebnisfenster", type(scr).__name__ == "RebuildResult",
              type(scr).__name__)
        allt = texts(scr)
        check("Fehlschlag mit erster Fehlerzeile", T["rebuild.failed"] in allt and "undefined variable" in allt)
        check("„Was ist passiert?“", T["nixerr.title"] in allt)
        check("Fehlerzeilen", "Fehlerzeilen dieses Durchlaufs: 1" in allt)
        check("gescheiterte Dienste", "x.service" in allt)
        check("Validator-Knopf", bool(scr.query("#validate")))
        check("kein Sicherungspunkt", not scr.query_one("#push").display)
        await p.click("#open-0"); await p.pause(1.0)
        check("Datei an der Stelle öffnen", app.current_file == "configuration.nix")



async def small():
    """Buttons stay whole in a small window (Martin 2026-12-26: the
    summary's Schließen was cut)."""
    import nico.terminal.app as appmod
    summ = dict(FAKE["/api/rebuild/summary"])
    summ["versions"] = {"system": [], "rest": [],
                        "mine": [{"name": f"p{i}", "before": "1", "after": "2"}
                                 for i in range(40)]}
    app = NicoTerminal(client)
    async with app.run_test(size=(120, 26)) as p:
        await p.pause(0.5)
        for scr in (appmod.RebuildSummary(client, summ),
                    appmod.RebuildResult(app, {"type": "done", "success": False,
                                          "error_lines": [f"error: {i}" for i in range(40)]})):
            app.push_screen(scr); await p.pause(0.6)
            btn = scr.query_one("#close")
            dlg = scr.query_one(".dialog")
            whole = btn.region.y + btn.region.height <= dlg.region.y + dlg.region.height
            check(f"kleines Fenster: Schließen ganz sichtbar ({type(scr).__name__})", whole,
                  (btn.region, dlg.region))
            scr.dismiss(None); await p.pause(0.3)

asyncio.run(run())
asyncio.run(small())
finish()
