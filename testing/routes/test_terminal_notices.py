"""Test: NiCo Terminal zeigt die Warnungen, die der Server als Kopfzeile schickt.

Codex (GPT-6), 2026-12-27, T-02 und T-06: Das Web liest bei jeder Antwort
vier Kopfzeilen (core.js _noteCheckpointError, _noteCheckpointSkipped,
_noteLinkOut, _noteIndexMarked); der Terminal-Client las keine davon. Ein
fehlgeschlagener oder unvollständiger Sicherungspunkt hieß im Terminal nur
„Geschrieben: configuration.nix“, eine Datei per Verknüpfung nach außen
blieb ohne Namen. Jetzt reicht der Client sie weiter (client.notices,
on_notice), das Terminal zeigt dieselben Texte wie das Web.

Geprüft mit echtem Server und echtem Git:
  1. Sicherungspunkt scheitert (index.lock) → Fenster mit Grund
  2. zu große Datei → Fenster mit Dateiname, „nichts hochgeladen“
  3. flake.nix nach außen verknüpft → Fenster mit Dateiname, je Datei
     einmal; ein interner Link bleibt ohne Warnung (Codex' Gegenprobe)
  4. außerhalb vorgemerkt → Frage; „Weitermachen“ legt den Sicherungspunkt an
  5. auch aus einem Arbeits-Thread (app._busy)
"""
import asyncio, os, pathlib, subprocess, tempfile  # noqa: F401
from terminal_env import *  # noqa: F401,F403
from terminal_env import CO, cfg, check, client, finish  # noqa: F401
from nico import git_manager  # noqa: E402
from nico.terminal.app import Dialog, NicoTerminal, T  # noqa: E402
from nico.terminal.client import notices  # noqa: E402


def git(*a):
    return subprocess.run(["git", *a], cwd=cfg, capture_output=True, text=True)


def shown(app):
    """Title and text of the dialog in front, or None."""
    s = app.screen
    return (s.t, str(s.body)) if isinstance(s, Dialog) else None


async def close(app, p, ok=False):
    app.screen.dismiss(ok)
    await p.pause(0.3)


print("\n0. Kopfzeilen lesen (ohne Server)")
check("ohne Kopfzeilen nichts", notices({}) == [])
check("Grund dekodiert", notices({"X-NiCo-Checkpoint-Error": "a%0Ab"}) == [("checkpoint_error", "a\nb")])
check("ERR_INDEX_MARKED fragt statt zu melden",
      notices({"X-NiCo-Checkpoint-Error": "ERR_INDEX_MARKED", "X-NiCo-Index-Marked": "1"})
      == [("index_marked", True)])
check("unlesbare Liste: trotzdem gewarnt, ohne Namen",
      notices({"X-NiCo-Checkpoint-Skipped": "%7Bkaputt"})
      == [("checkpoint_skipped", {"files": [], "more": 0, "pushed": False})])


async def run():
    app = NicoTerminal(client)
    async with app.run_test(size=(150, 45)) as p:
        await p.pause(0.8)
        while shown(app):                       # start windows, if any
            await close(app, p)

        print("\n1. Sicherungspunkt scheitert")
        lock = cfg / ".git" / "index.lock"
        lock.write_text("", encoding="utf-8")
        CO.write_text(CO.read_text(encoding="utf-8") + "# eins\n", encoding="utf-8")
        d = client.request("POST", "/api/write", {})
        await p.pause(0.5)
        got = shown(app)
        check("Fenster kommt", got is not None and "kein Sicherungspunkt" in got[1], got)
        check("… nennt den Grund", got is not None and "Grund:" in got[1], got)
        check("Schreiben selbst gelang", d.get("success") is True, d)
        client.request("POST", "/api/write", {})
        await p.pause(0.5)
        check("kein zweites Fenster darüber", len([s for s in app.screen_stack if isinstance(s, Dialog)]) == 1)
        await close(app, p)
        lock.unlink()
        client.request("POST", "/api/write", {})       # tidy: checkpoint now
        await p.pause(0.5)
        check("ohne Fehler kein Fenster", shown(app) is None, shown(app))

        print("\n2. Zu große Datei")
        old = git_manager.MAX_STAGE_BYTES
        git_manager.MAX_STAGE_BYTES = 1000
        (cfg / "gross.nix").write_text("{ }\n" + "# x\n" * 400, encoding="utf-8")
        client.request("POST", "/api/write", {})
        await p.pause(0.5)
        got = shown(app)
        check("Fenster mit Titel", got is not None and got[0] == T["git.skippedLarge.title"], got)
        check("… nennt die Datei", got is not None and "gross.nix" in got[1], got)
        check("… nichts automatisch hochgeladen",
              got is not None and T["git.skippedLarge.incomplete"] in got[1], got)
        await close(app, p)
        git_manager.MAX_STAGE_BYTES = old
        (cfg / "gross.nix").unlink()

        print("\n3. Verknüpfung nach außen")
        outside = pathlib.Path(tempfile.mkdtemp(prefix="nico-out-")) / "flake.nix"
        outside.write_text("{ outputs = { ... }: { }; }\n", encoding="utf-8")
        flake = cfg / "flake.nix"
        flake.symlink_to(outside)
        client.request("GET", "/api/flake/hosts")
        await p.pause(0.5)
        got = shown(app)
        check("Fenster nennt flake.nix", got is not None and "flake.nix" in got[1]
              and "Verknüpfung" in got[1], got)
        await close(app, p)
        client.request("GET", "/api/config")
        client.request("GET", "/api/flake/hosts")
        await p.pause(0.5)
        check("je Datei nur einmal", shown(app) is None, shown(app))
        flake.unlink()
        inner = cfg / "inner"
        inner.mkdir()
        (inner / "flake.nix").write_text("{ outputs = { ... }: { }; }\n", encoding="utf-8")
        flake.symlink_to(pathlib.Path("inner") / "flake.nix")
        client.request("GET", "/api/flake/hosts")
        await p.pause(0.5)
        check("interner Link: keine Warnung", shown(app) is None, shown(app))
        flake.unlink()
        subprocess.run(["rm", "-rf", str(inner)])
        client.request("POST", "/api/write", {})
        await p.pause(0.5)
        while shown(app):
            await close(app, p)

        print("\n4. Außerhalb vorgemerkt")
        (cfg / "a.nix").write_text("{ }\n", encoding="utf-8")
        (cfg / "b.nix").write_text("{ }\n", encoding="utf-8")
        git("add", "a.nix")                      # chosen outside NiCo, b.nix not
        head = git("rev-parse", "HEAD").stdout
        client.request("POST", "/api/write", {})
        await p.pause(0.5)
        got = shown(app)
        check("Frage kommt", got is not None and T["git.indexMarked"] in got[1], got)
        check("noch kein Sicherungspunkt", git("rev-parse", "HEAD").stdout == head)
        await close(app, p, ok=True)
        await p.pause(0.5)
        check("„Weitermachen“ legt ihn an", git("rev-parse", "HEAD").stdout != head)
        check("… mit beiden Dateien", "b.nix" in git("ls-files").stdout, git("ls-files").stdout)

        print("\n5. Aus einem Arbeits-Thread")
        lock.write_text("", encoding="utf-8")
        CO.write_text(CO.read_text(encoding="utf-8") + "# fuenf\n", encoding="utf-8")
        await asyncio.to_thread(client.request, "POST", "/api/write", {})
        await p.pause(0.5)
        got = shown(app)
        check("Fenster kommt auch dann", got is not None and "kein Sicherungspunkt" in got[1], got)
        lock.unlink()
        await close(app, p)
        # Clean start for 6: the scaled-down size limit would leave out the
        # still changed configuration.nix too, and the commit then fails.
        client.request("POST", "/api/write", {})
        await p.pause(0.5)
        check("aufgeräumt: nichts offen, kein Fenster",
              not git("status", "--porcelain").stdout.strip() and shown(app) is None,
              (git("status", "--porcelain").stdout, shown(app)))

        print("\n6. Warnung während des Wartefensters (Codex 2026-12-27, T-Busy)")
        # The answer's headers arrive, then the request is held a while
        # (as a slow body would be): the warning comes while Busy stands.
        import time
        from nico.terminal.app import Busy
        git_manager.MAX_STAGE_BYTES = 1000
        (cfg / "gross.nix").write_text("{ }\n" + "# x\n" * 400, encoding="utf-8")

        def slow():
            d = client.request("POST", "/api/write", {})
            time.sleep(0.4)
            return d
        task = asyncio.ensure_future(app._busy("Import", "…", slow))
        await p.pause(0.25)
        check("während der Anfrage: Wartefenster oben, keine Warnung darüber",
              isinstance(app.screen, Busy), type(app.screen).__name__)
        await task
        await p.pause(0.5)
        check("Wartefenster danach weg", not any(isinstance(s, Busy) for s in app.screen_stack),
              [type(s).__name__ for s in app.screen_stack])
        got = shown(app)
        check("Warnung bleibt bis zur Bestätigung, mit Dateiname",
              got is not None and "gross.nix" in got[1], got)
        await close(app, p)
        check("danach die Hauptansicht", len(app.screen_stack) == 1,
              [type(s).__name__ for s in app.screen_stack])
        git_manager.MAX_STAGE_BYTES = old
        (cfg / "gross.nix").unlink()
        client.request("POST", "/api/write", {})
        await p.pause(0.5)

        # A warning that comes while a route runs (the answer of `path`
        # carries it), the request held `hold` seconds after it.
        real = client.request

        def inject(path, answer=None, hold=0.5):
            def fake(method, p_, body=None, timeout=60):
                if p_ != path:
                    return real(method, p_, body, timeout)
                client._notice({"X-NiCo-Checkpoint-Error": "ERR_TEST_WARNING"})
                time.sleep(hold)
                return answer if answer is not None else real(method, p_, body, timeout)
            client.request = fake

        print("\n7. Warnung während der Rebuild-Vorprüfung (Codex 2026-12-27)")
        from nico.terminal.app import PrecheckWait
        inject("/api/rebuild/precheck", {"ok": True, "heavy": [], "fetch_mib": 1})
        task = asyncio.ensure_future(app._precheck("t", {"updateFlake": False, "updateInputs": [],
                                                          "safeMode": False}))
        await p.pause(0.25)
        check("während der Vorprüfung: ihr Fenster oben", isinstance(app.screen, PrecheckWait),
              type(app.screen).__name__)
        res = await task
        await p.pause(0.5)
        client.request = real
        check("Vorprüfung fertig", res == {"safeMode": False, "fetchMib": 1}, res)
        check("ihr Fenster ist weg", not any(isinstance(s, PrecheckWait) for s in app.screen_stack),
              [type(s).__name__ for s in app.screen_stack])
        got = shown(app)
        check("die Warnung steht danach", got is not None and "kein Sicherungspunkt" in got[1], got)
        await close(app, p)
        check("danach die Hauptansicht", len(app.screen_stack) == 1,
              [type(s).__name__ for s in app.screen_stack])

        print("\n8. Warnung beim Wiederherstellen eines Sicherungspunkts")
        (cfg / "zwei.nix").write_text("{ }\n", encoding="utf-8")
        client.request("POST", "/api/write", {"label": "Stand zwei"})
        await p.pause(0.5)
        await p.press("f6"); await p.pause(0.6)
        scr = app.screen
        await scr._open_rubric(T["admin.tab.zeitmaschine"], T["tm.sideConfig"]); await p.pause(0.8)
        await p.click("#a-checkpoints-r1"); await p.pause(0.4)
        check("Wiederherstellen fragt", shown(app) is not None, type(app.screen).__name__)
        inject("/api/git/rollback", hold=0.2)
        await p.click("#ok"); await p.pause(1.5)
        client.request = real
        check("wiederhergestellt", not (cfg / "zwei.nix").exists())
        got = shown(app)
        check("die Warnung steht, die Einstellungen sind zu",
              got is not None and "kein Sicherungspunkt" in got[1]
              and [type(s).__name__ for s in app.screen_stack] == ["Screen", "Dialog"],
              [type(s).__name__ for s in app.screen_stack])
        await close(app, p); await p.pause(0.5)
        check("danach das Hauptfenster", len(app.screen_stack) == 1,
              [type(s).__name__ for s in app.screen_stack])

        print("\n8b. _close schließt das gemeinte Fenster, nicht die Warnung darüber")
        from textual.screen import Screen
        under = Screen()
        app.push_screen(under); await p.pause(0.2)
        app._note("checkpoint_error", "ERR_TEST_WARNING"); await p.pause(0.4)
        task = asyncio.ensure_future(app._close(under))
        await p.pause(0.4)
        check("solange die Warnung steht: beide da",
              under in app.screen_stack and shown(app) is not None,
              [type(s).__name__ for s in app.screen_stack])
        await close(app, p); await task; await p.pause(0.3)
        check("nach der Bestätigung: auch das Fenster zu", len(app.screen_stack) == 1,
              [type(s).__name__ for s in app.screen_stack])

        print("\n9. Config-Wechsel: externe Links der neuen Config werden wieder genannt")
        import json as _json
        from terminal_env import SETTINGS
        ext_a = pathlib.Path(tempfile.mkdtemp(prefix="nico-out-a-")) / "flake.nix"
        ext_a.write_text("{ outputs = { ... }: { }; }\n", encoding="utf-8")
        (cfg / "flake.nix").symlink_to(ext_a)
        client.request("GET", "/api/flake/hosts")
        await p.pause(0.5)
        check("Config A: flake.nix schon in 3 genannt, kein zweites Mal", shown(app) is None, shown(app))
        cfg_b = pathlib.Path(tempfile.mkdtemp(prefix="nico-cfg-b-"))
        (cfg_b / "configuration.nix").write_text((cfg / "configuration.nix").read_text(encoding="utf-8"),
                                                 encoding="utf-8")
        (cfg_b / "config.json").write_text("{}", encoding="utf-8")
        ext_b = pathlib.Path(tempfile.mkdtemp(prefix="nico-out-b-")) / "flake.nix"
        ext_b.write_text("{ outputs = { ... }: { }; }\n", encoding="utf-8")
        (cfg_b / "flake.nix").symlink_to(ext_b)
        st = _json.loads(SETTINGS.read_text(encoding="utf-8"))
        st["configs"] = [str(cfg), str(cfg_b)]
        SETTINGS.write_text(_json.dumps(st), encoding="utf-8")
        ok = await app._switch_config(str(cfg_b), False)
        await p.pause(1.5)
        check("gewechselt", ok, ok)
        for _ in range(10):                      # start windows of the new config
            got = shown(app)
            if got and "flake.nix" in got[1]:
                break
            if len(app.screen_stack) == 1:
                client.request("GET", "/api/flake/hosts")
                await p.pause(0.5)
                continue
            app.screen.dismiss(False); await p.pause(0.4)
        got = shown(app)
        check("Config B: Warnung erscheint wieder", got is not None and "flake.nix" in got[1],
              (got, [type(s).__name__ for s in app.screen_stack]))

asyncio.run(run())
finish()
