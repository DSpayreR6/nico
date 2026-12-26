"""Test: NiCo Terminal, die Prüfungen beim Start wie im Web (setup.js
checkStatus): Startwächter vor dem Laden, danach Pflege der Versionierung,
Hardware-Abgleich und die Hinweiszeilen.

Echt: Startwächter mit lokalem Remote und zweitem Klon (ein anderer
Rechner hat hochgeladen), Pflege (fehlende .gitignore). Nachgestellt: die
Antwort des Hardware-Abgleichs (dieser Rechner ist nicht der Testrechner).

Gemeinsamer Aufbau: terminal_env.py (eigene Config, eigener Server).
"""
import subprocess, time  # noqa: F401
from terminal_env import CO, check, client, finish, cfg as CFG, tmp  # noqa: F401
from nico.terminal.app import NicoTerminal, DE  # noqa: E402
from textual.widgets import Select  # noqa: E402

print("7d. Start: Startwächter, Pflege, Hardware, Hinweise")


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
client.save_setting("machine", "git_sync", True)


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


def texts(scr, sel="Static"):
    return " ".join(str(w.render()) for w in scr.query(sel))


def name(app):
    return type(app.screen).__name__


async def run():
    import asyncio
    print("1. Auseinander → Startwächter mit „Beides zusammenführen“")
    other_commit("hosts/milet.nix", "{ ... }: { }\n", "milet: neu")
    # Not configuration.nix: a change outside NiCo there asks "Umbauen?"
    # on opening, which is right but not what this test is about.
    DESK = CFG / "modules" / "desk.nix"
    DESK.parent.mkdir(exist_ok=True)
    DESK.write_text("{ ... }: { }\n# desktop\n", encoding="utf-8")
    git("add", "-A"); git("commit", "-qm", "NiCo: rebuild succeeded")
    app = NicoTerminal(client)
    async with app.run_test(size=(150, 50)) as p:
        await p.pause(1.0)
        check("Startwächter vor dem Laden", name(app) == "GitStartGuard", name(app))
        scr = app.screen
        check("Titel auseinander", DE["git.startGuardDivergedTitle"] in texts(scr, "Label"))
        check("zeigt, was im Remote neu ist", "milet: neu" in texts(scr))
        check("Karten: zusammenführen, holen, erzwungen hochladen",
              all(scr.query(f"#card-{c}") for c in ("merge", "fetch", "send")))
        check("noch nichts geladen (Datei leer)", app.form is None)
        await p.click("#card-merge"); await p.pause(2.0)
        check("danach Hauptfenster", name(app) == "NicoTerminal" or app.screen is app.screen_stack[0],
              name(app))
        check("zusammengeführt", (CFG / "hosts/milet.nix").exists() and "# desktop" in DESK.read_text()
              and git("log", "-1", "--format=%s") == "NiCo: rebuild succeeded")
        check("Config geladen", app.form is not None)
        git("push", "-q")

    print("\n2. Ungesichert → „Als Sicherungspunkt behalten“")
    DESK = CFG / "modules" / "desk.nix"
    DESK.write_text(DESK.read_text() + "# unsaved\n", encoding="utf-8")
    app = NicoTerminal(client)
    async with app.run_test(size=(150, 50)) as p:
        await p.pause(1.0)
        scr = app.screen
        check("Startwächter ungesichert", name(app) == "GitStartGuard"
              and DE["git.startGuardDirtyTitle"] in texts(scr, "Label"), name(app))
        check("… Datei in der Liste", "modules/desk.nix" in texts(scr))
        check("Karten: verwerfen, behalten, hochladen",
              all(scr.query(f"#card-{c}") for c in ("discard", "commit", "send")))
        await p.click("#card-commit"); await p.pause(1.5)
        check("Sicherungspunkt angelegt, nichts mehr offen",
              git("status", "--porcelain") == "" and app.screen is app.screen_stack[0], name(app))

    print("\n3. Abbrechen → ohne Config")
    DESK.write_text(DESK.read_text() + "# again\n", encoding="utf-8")
    app = NicoTerminal(client)
    async with app.run_test(size=(150, 50)) as p:
        await p.pause(1.0)
        await p.click("#abort"); await p.pause(0.5)
        check("ohne Config: Hinweis", name(app) == "Aborted"
              and "ohne geladene Config" in texts(app.screen), name(app))
        check("… Datei nicht angefasst", "# again" in DESK.read_text())
    git("commit", "-qam", "again"); git("push", "-q")

    print("\n4. Pflege der Versionierung")
    gi = CFG / ".gitignore"
    gi.unlink()
    git("commit", "-qam", "ohne gitignore"); git("push", "-q")
    app = NicoTerminal(client)
    async with app.run_test(size=(150, 50)) as p:
        await p.pause(1.2)
        check("Pflege-Fenster nach dem Laden", name(app) == "Hygiene" and app.form is not None, name(app))
        check("… mit Zeile", DE["git.hygiene.gitignoreMissing"] in texts(app.screen))
        await p.click("#fix"); await p.pause(0.8)
        check("behoben: .gitignore da", gi.exists())
        check("danach Hauptfenster", app.screen is app.screen_stack[0], name(app))
    git("push", "-q")

    print("\n5. Hardware-Abgleich")
    FAKE["/api/hardware/check"] = {
        "allowed": True, "blocking": True, "action": "replace", "this_host": "desk",
        "target": {"path": "hosts/desk/hardware-configuration.nix"},
        "targets": [{"host": "desk", "path": "hosts/desk/hardware-configuration.nix", "exists": True,
                     "is_this_host": True},
                    {"host": "milet", "path": "hosts/milet/hardware-configuration.nix", "exists": False}],
        "files": [{"path": "hosts/desk/hardware-configuration.nix", "verdict": "mismatch",
                   "missing": ["uuid-a", "uuid-b"]}],
        "sources": [{"id": "local", "label": "nixos-generate-config", "verdict": "match", "usable": True},
                    {"id": "x", "label": "alt", "verdict": "mismatch", "usable": False}]}
    FAKE["/api/hardware/apply"] = {"success": True, "hardware": {"blocking": False}}
    app = NicoTerminal(client)
    async with app.run_test(size=(150, 50)) as p:
        await p.pause(1.2)
        scr = app.screen
        check("Hardware-Fenster", name(app) == "HardwareCheck", name(app))
        check("… Einleitung mit Rechnername", "desk" in texts(scr) and DE["hw.gMismatch"] in texts(scr))
        check("… nichts vorausgewählt, Knopf aus", scr.query_one("#apply").disabled)
        scr.query_one("#hw-host", Select).value = "t0"
        scr.query_one("#hw-source", Select).value = "x"
        await p.pause(0.3)
        check("unbrauchbare Quelle: Knopf bleibt aus", scr.query_one("#apply").disabled)
        scr.query_one("#hw-source", Select).value = "local"
        await p.pause(0.3)
        check("Host + Quelle: Knopf an", not scr.query_one("#apply").disabled)
        await p.click("#apply"); await p.pause(0.6)
        check("eingetragen", sent.get("/api/hardware/apply") == {"action": "replace", "host": "desk",
                                                                  "source": "local"},
              sent.get("/api/hardware/apply"))
        check("danach Hauptfenster", app.screen is app.screen_stack[0], name(app))
    del FAKE["/api/hardware/check"]

    print("\n6. Hinweiszeilen")
    FAKE["/api/git/remote-status"] = {"has_git": True, "has_remote": True, "behind": 2}
    app = NicoTerminal(client)
    async with app.run_test(size=(150, 50)) as p:
        await p.pause(1.2)
        b = app.m("#banner-git-remote")
        check("Remote ist weiter: Zeile", b.display and "2 neue" in texts(b), texts(b))
        await p.click("#banner-x-git-remote"); await p.pause(0.3)
        check("✕ blendet aus", not b.display)


import asyncio  # noqa: E402
asyncio.run(run())
finish()
