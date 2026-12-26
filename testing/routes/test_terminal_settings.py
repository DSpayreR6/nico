"""Test: NiCo Terminal, F6 Einstellungen (admin.js) – die Zeilen, die mehr
als einen Wert speichern oder ein Fenster haben: Config-Pfad, Symlink,
Standard-Host, NiCo Tray, Sektionen, Verzeichnisse, Update-Modus, Remote,
Ausgenommene Dateien, Pflege, Validator-Regeln. Was außerhalb der Config
wirkt (sudo, Tray, Remote-Prüfung), wird nachgestellt.

Gemeinsamer Aufbau: terminal_env.py (eigene Config, eigener Server).
"""
from terminal_env import CONFIG, SETTINGS, check, client, finish, stored, cfg as CFG  # noqa: F401
from nico.terminal.app import NicoTerminal, DE  # noqa: E402
from textual.widgets import Input, Select, Switch, TextArea  # noqa: E402

print("7g. Einstellungen (F6)")

real = client.request
FAKE, sent = {}, {}


def fake_request(method, path, body=None, timeout=60):
    key = path.split("?")[0]
    if key in FAKE:
        sent.setdefault(key, []).append(body)
        v = FAKE[key]
        return v(body) if callable(v) else v
    return real(method, path, body, timeout)


client.request = fake_request
FAKE["/api/symlink/status"] = {"status": "symlink", "points_to_nico": False, "target": "/alt",
                               "nico_dir": str(CFG), "has_backup": True}
FAKE["/api/symlink/retarget"] = {"success": True, "target": str(CFG)}
FAKE["/api/sudo/acquire"] = {"nonce": "n1"}
FAKE["/api/tray"] = lambda b: {"can_autostart": False, "running": False} if b is None else {"ok": True}
FAKE["/api/flake/hosts"] = {"flake_mode": True, "hosts": [{"name": "nix-a"}, {"name": "nix-b"}]}
FAKE["/api/autoupgrade/mode"] = lambda b: {"mode": "click", "host": "nix-a"} if b is None else {"ok": True}
FAKE["/api/git/set-remote"] = lambda b: ({"success": True} if b.get("force")
                                         else {"check_failed": True, "error_code": "NO_KEY"})


def texts(scr, sel="Static"):
    return " ".join(str(w.render()) for w in scr.query(sel))


def name(app):
    return type(app.screen).__name__


async def run():
    app = NicoTerminal(client)
    async with app.run_test(size=(160, 50)) as p:
        await p.pause(0.8)
        await p.press("f6"); await p.pause(0.6)
        scr = app.screen
        tree = scr.query_one("#set-tree")
        groups = [str(n.label) for n in tree.root.children]
        check("Reiter wie im Web", groups[:3] == [DE["admin.settings.subtabNico"],
                                                  DE["admin.settings.subtabConfig"], "Zeitmaschine"], groups)

        async def rubric(name_, group):
            def walk(n):
                yield n
                for c in n.children:
                    yield from walk(c)
            node = next(n for n in walk(tree.root) if n.data and n.data == (group, name_))
            tree.select_node(node); await p.pause(0.7)
        NICO, CONF = DE["admin.settings.subtabNico"], DE["admin.settings.subtabConfig"]
        await rubric(DE["admin.settings.rubrikGeneral"], NICO)
        box = texts(scr, "#set-fields Static")
        check("Config-Pfad steht da", str(CFG) in box, box[:200])
        check("Symlink zeigt woandershin: Umstellen + Entfernen",
              bool(scr.query("#a-symlink-retarget")) and bool(scr.query("#a-symlink-remove")))
        sel = scr.query_one("#a-default_host", Select)
        check("Standard-Host mit „keiner“ und den Hosts", [v for _l, v in sel._options] == ["", "nix-a", "nix-b"],
              sel._options)
        sel.value = "nix-b"; await p.pause(0.5)
        check("Standard-Host gespeichert", stored(SETTINGS).get("default_host") == "nix-b",
              stored(SETTINGS).get("default_host"))
        check("Tray: Hinweis ohne feste Installation", DE["admin.settings.trayNoAutostart"] in box)
        scr.query_one("#a-tray", Switch).value = True; await p.pause(0.5)
        check("Tray: an geschickt", sent.get("/api/tray", [None])[-1] == {"on": True}, sent.get("/api/tray"))

        await p.click("#a-symlink-retarget"); await p.pause(0.5)
        check("Umstellen fragt", name(app) == "Dialog" and "/alt" in texts(app.screen))
        await p.click("#ok"); await p.pause(0.4)
        check("dann sudo", name(app) == "SudoPrompt", name(app))
        app.screen.query_one(Input).value = "pw"
        await p.press("enter"); await p.pause(0.8)
        check("umgestellt mit der Nonce", sent.get("/api/symlink/retarget") == [{"sudo_nonce": "n1"}],
              sent.get("/api/symlink/retarget"))

        await p.click("#a-config_path"); await p.pause(0.4)
        check("Config-Pfad: Fenster mit Hinweis", name(app) == "PathChange"
              and DE["admin.settingsPathHint"] in texts(app.screen))
        await p.click("#ok"); await p.pause(0.4)
        check("unverändert: schließt nur", app.screen is scr, name(app))

        await rubric(DE["admin.settings.rubrikAppearance"], NICO)
        await p.click("#a-sections"); await p.pause(0.5)
        check("Sektionen: ein Schalter je Sektion", name(app) == "SectionsSettings"
              and len(app.screen.query("Switch")) == 14)
        app.screen.query_one("#ss-FONT", Switch).value = False
        await p.click("#ok"); await p.pause(0.5)
        check("ausgeblendete Sektion gespeichert", stored(SETTINGS).get("hidden_sections") == ["FONT"],
              stored(SETTINGS).get("hidden_sections"))

        await rubric(DE["admin.settings.rubrikDirs"], CONF)
        check("drei Verzeichnisse", "hosts" in texts(scr, "#set-fields Static")
              and "modules" in texts(scr, "#set-fields Static"))
        await p.click("#a-dirs"); await p.pause(0.5)
        check("Verzeichnis-Fenster", name(app) == "DirsChange", name(app))
        app.screen.query_one("#dc-hosts_dir", Input).value = "rechner"
        await p.click("#ok"); await p.pause(0.6)
        check("Hosts-Verzeichnis gespeichert", stored(CONFIG).get("hosts_dir") == "rechner"
              and app.hosts_dir == "rechner", stored(CONFIG).get("hosts_dir"))
        check("Zeile zeigt den neuen Namen", "rechner" in texts(scr, "#set-fields Static"))

        await rubric(DE["admin.settings.rubrikRebuild"], CONF)
        check("Update-Modus mit Hostname", tr_upd() in texts(scr, "#set-fields Label"))
        scr.query_one("#a-auto_update", Select).value = "ask"; await p.pause(0.5)
        check("Update-Modus geschickt", sent.get("/api/autoupgrade/mode", [None])[-1] == {"mode": "ask"})

        await rubric(DE["admin.settings.rubrikGit"], CONF)
        check("Remote-Zeile, Pflege-Zeilen", all(scr.query(f"#a-{k}") for k in
                                                 ("remote", "gitignore", "foreign_cleanup", "large_cleanup")))
        await p.click("#a-remote"); await p.pause(0.5)
        check("Remote-Fenster", name(app) == "RemoteSetup", name(app))
        check("eigene URL vorbelegt", app.screen.query_one("#ra-platform", Select).value == "custom")
        app.screen.query_one("#ra-platform", Select).value = "github"; await p.pause(0.2)
        app.screen.query_one("#ra-user", Input).value = "martin"
        app.screen.query_one("#ra-repo", Input).value = "cfg"
        await p.pause(0.2)
        await p.click("#ok"); await p.pause(0.8)
        check("Prüfung fehlgeschlagen: Grund + „Trotzdem speichern“", name(app) == "RemoteSetup"
              and DE["git.pushErr.NO_KEY"][:20] in texts(app.screen) and bool(app.screen.query("#force")),
              name(app))
        await p.click("#force"); await p.pause(0.8)
        check("gespeichert mit force", sent["/api/git/set-remote"][-1] ==
              {"url": "git@github.com:martin/cfg.git", "force": True}, sent["/api/git/set-remote"])
        check("zurück auf der Seite", app.screen is scr, name(app))

        await p.click("#a-gitignore"); await p.pause(0.6)
        check(".gitignore bearbeiten", name(app) == "GitignoreEdit", name(app))
        ta = app.screen.query_one(TextArea)
        ta.text = ta.text + "\nmein-geheimnis\n"
        await p.click("#ok"); await p.pause(0.6)
        check(".gitignore gespeichert", "mein-geheimnis" in (CFG / ".gitignore").read_text())

        await p.click("#a-foreign_cleanup"); await p.pause(0.6)
        check("Fremddateien prüfen: nichts gefunden", name(app) == "Dialog"
              and DE["git.foreign.cleanupNone"] in texts(app.screen), name(app))
        await p.press("escape"); await p.pause(0.3)

        await rubric(DE["admin.settings.rubrikEditor"], CONF)
        await p.click("#a-vrules"); await p.pause(0.6)
        vr = app.screen
        check("Validator-Regeln nach Schwere", name(app) == "ValidationRules"
              and bool(vr.query("#vr-g-error")) and bool(vr.query("#vr-g-warning")), name(app))
        gs = vr.query_one("#vrg-warning", Switch)
        gs.value = False; await p.pause(0.3)
        offs = [w.value for w in vr.query("Switch.vr-warning")]
        check("Gruppenschalter: alle Warnungen aus", offs and not any(offs))
        check("Überschrift zählt", "aus" in str(vr.query_one("#vr-g-warning").title))
        vr.query_one("#vrg-error", Switch).value = False; await p.pause(0.5)
        check("alle Fehler aus: fragt erst", name(app) == "Dialog"
              and DE["admin.validation.errorsOffOk"] in texts(app.screen, "Button"))
        await p.click("#cancel"); await p.pause(0.4)
        check("abgelehnt: Fehler bleiben an", all(w.value for w in vr.query("Switch.vr-error")))
        await p.click("#ok"); await p.pause(0.6)
        rules = stored(CONFIG).get("validation_rules") or {}
        check("Regeln gespeichert", rules and any(v is False for v in rules.values())
              and all(rules[r] for r in rules if r in {w.id[3:] for w in vr.query("Switch.vr-error")}))


def tr_upd():
    return DE["admin.settings.autoUpdateMode"].replace("{0}", "nix-a")


import asyncio  # noqa: E402
asyncio.run(run())
finish()
