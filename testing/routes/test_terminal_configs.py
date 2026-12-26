"""Test: NiCo Terminal, Config-Verwaltung unter F5 (configs.js): eigene
Config oben, fremde darunter; Öffnen lädt alles wie ein Start, eine fremde
Config trägt das Abzeichen und hat keinen Rebuild; Entfernen; Als eigene
festlegen (Hardware-Antwort nachgestellt); zurück zur eigenen.

Gemeinsamer Aufbau: terminal_env.py (eigene Config, eigener Server).
"""
import subprocess  # noqa: F401
from terminal_env import CO, check, client, finish, cfg as CFG, tmp  # noqa: F401
from nico import config_manager, generator  # noqa: E402
from nico.terminal.app import NicoTerminal, DE  # noqa: E402

print("7e. Config-Verwaltung")

other = tmp / "raspi"
other.mkdir()
(other / "configuration.nix").write_text(
    generator.generate_configuration_nix({"hostname": "raspi", "username": "pi"}), encoding="utf-8")
(other / ".gitignore").write_text((CFG / ".gitignore").read_text(), encoding="utf-8")
for args in (["init", "-q", "-b", "main"], ["config", "user.email", "t@t"],
             ["config", "user.name", "t"], ["add", "-A"], ["commit", "-q", "-m", "init"]):
    subprocess.run(["git"] + args, cwd=other, capture_output=True)
gone = tmp / "weg"
gone.mkdir()
config_manager.register_config(str(other), own=False)
config_manager.register_config(str(gone), own=False)
gone.rmdir()
config_manager.save_app_settings({"nixos_config_dir": str(CFG)})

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
FAKE["/api/symlink/status"] = {"status": "none"}


def texts(scr, sel="Static"):
    return " ".join(str(w.render()) for w in scr.query(sel))


def name(app):
    return type(app.screen).__name__


async def run():
    app = NicoTerminal(client)
    async with app.run_test(size=(150, 50)) as p:
        await p.pause(0.8)
        check("im Tools-Menü", ("configs", DE["header.cfgMgr"]) in app._tools_items())
        app._menu_choice("configs"); await p.pause(0.6)
        scr = app.screen
        check("Fenster", name(app) == "ConfigManager", name(app))
        t = texts(scr)
        check("eigene oben, offen", DE["cfgmgr.ownHead"] in t and DE["cfgmgr.isOpen"] in t)
        check("fremde darunter, fehlendes Verzeichnis markiert", "raspi" in t and DE["cfgmgr.missing"] in t)
        btn = {b.id: str(b.label) for b in scr.query("Button")}
        i_r = next(int(k.split("-")[1]) for k, v in btn.items() if k.startswith("open-"))
        check("raspi: Öffnen und Entfernen, weg: nur Entfernen",
              sum(k.startswith("open-") for k in btn) == 1 and sum(k.startswith("remove-") for k in btn) == 2)
        check("eigene: kein Entfernen, kein Öffnen (offen)", "remove-0" not in btn and "open-0" not in btn)

        print("Entfernen")
        rm = next(k for k in btn if k.startswith("remove-") and k != f"remove-{i_r}")
        await p.click(f"#{rm}"); await p.pause(0.4)
        check("Rückfrage", name(app) == "Dialog" and "weg" in texts(app.screen))
        await p.click("#ok"); await p.pause(0.6)
        check("weg ist aus der Liste, Dateien unberührt", name(app) == "ConfigManager"
              and "weg" not in texts(app.screen))

        print("Öffnen")
        bid = next(b.id for b in app.screen.query("Button") if (b.id or "").startswith("open-"))
        app.values["hostname"] = "vorher"
        await p.click(f"#{bid}"); await p.pause(2.0)
        check("vorher gespeichert", 'networking.hostName = "vorher"' in CO.read_text())
        check("offen: raspi", config_manager.get_nixos_config_dir() == str(other))
        check("Hauptfenster mit raspi geladen", app.screen is app.screen_stack[0]
              and app.values.get("hostname") == "raspi", (name(app), app.values.get("hostname")))
        check("Abzeichen „fremde Config“", DE["cfgmgr.otherBadge"] in str(app.m("#title").render()))
        check("Rebuild ausgegraut", ("!rebuild", DE["header.nixosRebuild"]) in app._nixos_items())

        print("Als eigene festlegen")
        FAKE["/api/hardware/check"] = {"allowed": True, "blocking": False}
        FAKE["/api/configs/make-own"] = {"success": True}
        app._menu_choice("configs"); await p.pause(0.6)
        check("offene fremde: Als eigene festlegen", bool(app.screen.query("Button")) and any(
            (b.id or "").startswith("own-") for b in app.screen.query("Button")))
        bid = next(b.id for b in app.screen.query("Button") if (b.id or "").startswith("own-"))
        await p.click(f"#{bid}"); await p.pause(0.4)
        check("Rückfrage", name(app) == "Dialog" and "raspi" in texts(app.screen))
        await p.click("#ok"); await p.pause(0.8)
        check("Hardware als eigene geprüft, festgelegt", "/api/configs/make-own" in sent)
        check("Meldung", name(app) == "Dialog" and DE["cfgmgr.madeOwn"] in texts(app.screen), name(app))
        await p.click("#ok"); await p.pause(1.0)
        del FAKE["/api/configs/make-own"]

        print("Passt nicht")
        FAKE["/api/hardware/check"] = {"allowed": False}
        app._menu_choice("configs"); await p.pause(0.6)
        # the real make-own did not happen (faked): raspi is still a foreign one
        bid = next((b.id for b in app.screen.query("Button") if (b.id or "").startswith("own-")), None)
        if bid:
            await p.click(f"#{bid}"); await p.pause(0.4)
            await p.click("#ok"); await p.pause(0.5)
            check("Lesen nicht freigegeben: Frage", name(app) == "Choice"
                  and DE["cfgmgr.askHardware"] in texts(app.screen), name(app))
            await p.click("#ch-cancel"); await p.pause(0.5)
            check("abgebrochen: zurück in der Liste", name(app) == "ConfigManager", name(app))
        else:
            check("Knopf da", False)

        print("Zurück zur eigenen")
        bid = next(b.id for b in app.screen.query("Button") if (b.id or "").startswith("open-"))
        await p.click(f"#{bid}"); await p.pause(2.0)
        check("eigene wieder offen, ohne Abzeichen", config_manager.get_nixos_config_dir() == str(CFG)
              and DE["cfgmgr.otherBadge"] not in str(app.m("#title").render())
              and app.values.get("hostname") == "vorher", app.values.get("hostname"))


import asyncio  # noqa: E402
asyncio.run(run())
finish()
