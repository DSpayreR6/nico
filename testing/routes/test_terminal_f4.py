"""Test: NiCo Terminal, F4 – Sicherungspunkt, Dry-Run, Rebuild-Logs,
Hochladen, Holen, Diff (wie das NixOS-Menü im Web, ui.js/save.js/rebuild.js).

Echt: Sicherungspunkt, Hochladen, Holen und Zusammenführen gegen einen
lokalen Remote mit einem zweiten Klon (ein anderer Rechner). Nachgestellt:
der Dry-Run selbst (nix) und die Liste der Rebuild-Logs.

Gemeinsamer Aufbau: terminal_env.py (eigene Config, eigener Server).
"""
import subprocess, time  # noqa: F401
from terminal_env import CO, check, client, finish, cfg as CFG, tmp  # noqa: F401
from nico.terminal.app import NicoTerminal, DE  # noqa: E402
from textual.widgets import Input, Switch  # noqa: E402

print("7c. F4: Sicherungspunkt, Dry-Run, Logs, Hochladen, Holen, Diff")


def git(*args, cwd=CFG):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True).stdout.strip()


bare = tmp / "remote.git"
other = tmp / "other"
subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], check=True)
git("remote", "set-url", "origin", str(bare))
git("push", "-q", "-u", "origin", "main")
subprocess.run(["git", "clone", "-q", str(bare), str(other)], check=True)
for k in ("user.name", "user.email"):
    git("config", k, "t", cwd=other)


def other_commit(path, text, msg):
    git("pull", "-q", "--rebase", cwd=other)
    p = other / path
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    git("add", "-A", cwd=other); git("commit", "-qm", msg, cwd=other); git("push", "-q", cwd=other)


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
DRY = {}


def fake_events(from_index=0, job=None):
    sent["events-job"] = job
    time.sleep(0.8)
    yield {"type": "done", "kind": "dryrun", "success": DRY.get("ok"), "dry": dict(DRY)}


client.events = fake_events
FAKE["/api/dry-run"] = {"success": True, "job_id": "d1"}
FAKE["/api/rebuild/ack"] = {"success": True}


def texts(scr, sel="Static"):
    return " ".join(str(w.render()) for w in scr.query(sel))


def ids(items):
    return [o for o, _l in items]


async def run():
    app = NicoTerminal(client)
    async with app.run_test(size=(150, 50)) as p:
        await p.pause(0.5)
        print("Menü")
        check("Abgleich aus: ohne Hochladen/Holen/Diff",
              ids(app._nixos_items()) == ["save", "validate", "dryrun", "rebuild", "logs"],
              ids(app._nixos_items()))
        client.save_setting("machine", "git_sync", True)
        # two checkpoints already: init and the tidy .gitignore (terminal_env)
        check("mit Remote: Hochladen und Holen, Diff ab zwei Sicherungspunkten",
              ids(app._nixos_items()) == ["save", "validate", "dryrun", "rebuild", "logs",
                                          "push", "pull", "diff"], ids(app._nixos_items()))
        check("Texte aus der Sprachdatei", dict(app._nixos_items())["save"] == DE["header.nixosSave"])

        print("Sicherungspunkt")
        start_msg = git("log", "-1", "--format=%s")
        app.values["hostname"] = "neu1"
        app._menu_choice("save"); await p.pause(0.8)
        scr = app.screen
        check("Fenster Sicherungspunkt", type(scr).__name__ == "WriteConfirm", type(scr).__name__)
        check("… mit „& hochladen“", bool(scr.query("#push")))
        check("… Dry-Run vorher an", scr.query_one("#wc-dry", Switch).value)
        DRY.clear(); DRY.update({"ok": False, "output": "error: undefined variable 'foo'"})
        scr.query_one("#wc-label", Input).value = "Mein Punkt"
        await p.click("#ok"); await p.pause(2.0)
        check("Dry-Run fehlgeschlagen: Fenster bleibt, Meldung darin",
              app.screen is scr and "undefined variable" in str(scr.query_one("#wc-result").render()))
        check("… Ereignisse dieses Laufs", sent.get("events-job") == "d1")
        check("… gespeichert, aber kein Sicherungspunkt", 'networking.hostName = "neu1"'
              in CO.read_text() and git("log", "-1", "--format=%s") == start_msg)
        scr.query_one("#wc-dry", Switch).value = False
        await p.click("#ok"); await p.pause(1.5)
        check("Sicherungspunkt mit Bezeichnung", "Mein Punkt" in git("log", "-1", "--format=%s"),
              git("log", "-1", "--format=%s"))
        check("nicht hochgeladen (automatisch aus)", git("rev-parse", "HEAD") != git("rev-parse", "main", cwd=bare))

        print("Diff")
        app._menu_choice("diff"); await p.pause(0.8)
        scr = app.screen
        check("Diff-Fenster", type(scr).__name__ == "MarkupViewer"
              and DE["diff.lastCommitTitle"] in texts(scr, "Label"), type(scr).__name__)
        check("… mit der Änderung", "neu1" in texts(scr))
        await p.click("#close"); await p.pause(0.3)

        print("Hochladen")
        app._menu_choice("push"); await p.pause(1.5)
        scr = app.screen
        check("Hochgeladen-Fenster", type(scr).__name__ == "TransferInfo"
              and DE["git.transfer.pushTitle"] in texts(scr, "Label"), type(scr).__name__)
        check("im Remote", git("rev-parse", "HEAD") == git("rev-parse", "main", cwd=bare))
        await p.click("#ok"); await p.pause(0.3)

        print("Holen, auseinander")
        other_commit("hosts/milet.nix", "{ ... }: { }\n", "milet: neu")
        app.values["hostname"] = "neu2"
        await app._save_all_open()
        git("commit", "-qam", "NiCo: lokal")
        app._menu_choice("pull"); await p.pause(1.5)
        scr = app.screen
        check("Geholt-Fenster", type(scr).__name__ == "TransferInfo"
              and "milet: neu" in texts(scr), type(scr).__name__)
        await p.click("#ok"); await p.pause(0.5)
        check("beide Seiten lokal, lokaler obenauf", (CFG / "hosts/milet.nix").exists()
              and git("log", "-1", "--format=%s") == "NiCo: lokal")

        print("Hochladen abgelehnt → Zusammenführen und hochladen")
        other_commit("hosts/milet2.nix", "{ ... }: { }\n", "milet: zwei")
        app._menu_choice("push"); await p.pause(1.5)
        scr = app.screen
        check("Fehlerfenster mit Zusammenführen", type(scr).__name__ == "PushError"
              and bool(scr.query("#merge")), type(scr).__name__)
        await p.click("#merge"); await p.pause(2.0)
        scr = app.screen
        check("danach: was hereinkam", type(scr).__name__ == "TransferInfo"
              and "milet: zwei" in texts(scr), type(scr).__name__)
        await p.click("#ok"); await p.pause(0.5)
        check("im Remote angekommen", git("rev-parse", "HEAD") == git("rev-parse", "main", cwd=bare))

        print("Dry-Run")
        # the gate itself is tested with the rebuild; here it lets through
        FAKE["/api/validate"] = {"findings": []}
        DRY.clear(); DRY.update({"ok": False, "output": "error: attribute 'x' missing",
                                 "changed_during": True,
                                 "explain": [{"code": "attr_missing", "data": {"name": "x"},
                                              "file": "configuration.nix", "line": 3}]})
        app._menu_choice("dryrun"); await p.pause(0.4)
        scr = app.screen
        check("Dry-Run-Fenster, läuft", type(scr).__name__ == "DryRunWindow"
              and ":" in str(scr.query_one("#dr-output").render()), type(scr).__name__)
        await p.pause(2.0)
        check("Fehler gefunden", DE["dryrun.failed"] in str(scr.query_one("#dr-status").render()))
        check("Klartext + Datei-Knopf", bool(scr.query("#open-0")))
        check("Hinweis geändert während", scr.query_one("#dr-note").display)
        check("Validator-Knopf", scr.query_one("#validate").display)
        await p.click("#close"); await p.pause(0.3)
        DRY.clear(); DRY.update({"ok": True, "output": ""})
        app._menu_choice("dryrun"); await p.pause(2.5)
        scr = app.screen
        check("Erfolgreich", DE["dryrun.success"] in str(scr.query_one("#dr-status").render()))
        check("… kein Validator-Knopf", not scr.query_one("#validate").display)
        await p.click("#close"); await p.pause(0.3)

        print("Rebuild-Logs")
        FAKE["/api/rebuild/logs"] = {"keep": 10, "logs": [
            {"name": "a.log", "result": "ok", "mode": "switch", "host": "", "date": "2026-12-26 15:50", "size": 2048},
            {"name": "b.log", "result": "failed", "mode": "boot", "host": "", "date": "2026-12-25 10:00", "size": 10}]}
        client.text = lambda path: (200, "building …\nfertig\n") if "a.log" in path else (404, "{}")
        app._menu_choice("logs"); await p.pause(0.6)
        scr = app.screen
        check("Logs-Liste", type(scr).__name__ == "RebuildLogs"
              and DE["logs.ok"] in texts(scr) and DE["logs.failed"] in texts(scr), type(scr).__name__)
        check("… Größe", "2 KB" in texts(scr))
        await p.click("#log-0"); await p.pause(0.5)
        check("Log im Betrachter", type(app.screen).__name__ == "TextViewer"
              and "fertig" in app.screen.text)
        await p.press("escape"); await p.pause(0.2); await p.press("escape"); await p.pause(0.2)

        print("Kleines Fenster")
    app = NicoTerminal(client)
    async with app.run_test(size=(90, 22)) as p:
        await p.pause(0.5)
        app._menu_choice("save"); await p.pause(0.8)
        scr = app.screen
        b = scr.query_one("#ok")
        def shown(w):
            r = w.region
            return all(scr.get_widget_at(r.x + 1, y)[0] is w for y in range(r.y, r.bottom))
        check("Sicherungspunkt: Knöpfe und Eingabe ganz sichtbar",
              shown(b) and shown(scr.query_one("#wc-label")), b.region)

        await p.press("escape"); await p.pause(0.2)

    print("Wiederherstellen nach Neustart")
    FAKE["/api/rebuild/status"] = {"job": {"mode": "dryrun", "running": True, "id": "d9",
                                             "started": time.time() - 30}}
    DRY.clear(); DRY.update({"ok": True, "output": ""})
    app = NicoTerminal(client)
    async with app.run_test(size=(150, 50)) as p:
        await p.pause(0.6)
        scr = app.screen
        check("laufender Dry-Run: Fenster wieder da, mit Zeit", type(scr).__name__ == "DryRunWindow"
              and "0:3" in str(scr.query_one("#dr-output").render()), type(scr).__name__)
        await p.pause(1.5)
        check("… dann sein Ergebnis", DE["dryrun.success"] in str(scr.query_one("#dr-status").render())
              and sent.get("events-job") == "d9")


import asyncio  # noqa: E402
asyncio.run(run())
finish()
