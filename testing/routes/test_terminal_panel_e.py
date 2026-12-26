"""Test: NiCo Terminal – „flake.nix anlegen“ wie im Web (save.js
createFlake) und Fehlercodes als Text der Sprachdatei (core.js tErr).

Eigene Datei, weil der Knopf die Wegwerf-Config auf Flakes umstellt.
Gemeinsamer Aufbau: terminal_env.py (eigene Config, eigener Server).
"""
import asyncio, sys  # noqa: F401
from terminal_env import CO, cfg, check, client, finish  # noqa: F401
from nico.terminal.app import NicoTerminal, t_err  # noqa: E402

print("6m. Fehlertexte wie im Web")
check("Code → Text der Sprachdatei", t_err("ERR_CHANGED_OUTSIDE").startswith("Die Datei wurde"),
      t_err("ERR_CHANGED_OUTSIDE"))
check("unbekannter Code bleibt lesbar", t_err("ERR_GIBT_ES_NICHT") == "ERR_GIBT_ES_NICHT")
check("kein Code: allgemeiner Fehler", t_err("") == "Fehler.")

print("\n6n. Nix & System: flake.nix anlegen")


async def flake():
    app = NicoTerminal(client)
    async with app.run_test(size=(150, 50)) as p:
        await p.pause(0.5)
        tree = app.query_one("#chapters")
        node = next(n for n in tree.root.children if str(n.label) == "Nix & System")
        node.expand(); await p.pause(0.2)
        tree.select_node(node.children[0]); await p.pause(0.5)
        check("ohne flake.nix: Knopf „flake.nix anlegen“", bool(app.query("#flake-create-btn")))
        app.query_one("#flake-create-btn").press(); await p.pause(0.4)
        dlg = app.screen
        check("Dialog mit Hostname als Vorschlag", dlg.query_one("#fc-host").value == "t",
              dlg.query_one("#fc-host").value)
        dlg.query_one("#fc-host").value = "1x"; await p.pause(0.2)
        check("ungültiger Name: Anlegen gesperrt, Fehlertext",
              dlg.query_one("#ok").disabled and dlg.query_one("#fc-error").display)
        dlg.query_one("#fc-host").value = "t3"; await p.pause(0.2)
        body = str(dlg.query_one("#fc-body").render())
        check("Schritte nennen Verzeichnis und Host", "hosts/t3" in body and "„t3“" in body, body[:120])
        dlg.query_one("#ok").press()
        for _ in range(40):
            await p.pause(0.2)
            if (cfg / "flake.nix").exists() and app.screen is app.screen_stack[0]:
                break
        await p.pause(0.5)
        check("flake.nix angelegt", (cfg / "flake.nix").exists())
        check("Host t3 in der flake.nix", "t3" in (cfg / "flake.nix").read_text(encoding="utf-8"))
        check("Hostname vorher geschrieben", 'networking.hostName = "t3"' in CO.read_text(encoding="utf-8"))
        tree.select_node(node.children[0]); await p.pause(0.5)
        check("danach kein Knopf und kein Hinweis mehr",
              not app.query("#flake-create-btn") and not app.query("#flake-create-hint"))

asyncio.run(flake())

print("\n6o. Wartung & Snapshots: Snapper-Subvolumes")


async def snapper():
    app = NicoTerminal(client)
    async with app.run_test(size=(150, 60)) as p:
        await p.pause(0.5)
        tree = app.query_one("#chapters")
        node = next(n for n in tree.root.children if str(n.label) == "Wartung & Snapshots")
        node.expand(); await p.pause(0.2)
        tree.select_node(node.children[1]); await p.pause(0.5)
        check("Subvolumes erst mit Snapper", not app.query_one("#row-snapper_configs").display)
        app.query_one("#f-snapper_enable").value = True; await p.pause(0.3)
        check("Snapper an: Liste da", app.query_one("#row-snapper_configs").display)
        app.query_one("#sn-add").press(); await p.pause(0.5)
        card = app.query_one("#sn-card-0")
        check("neuer Eintrag offen, Titel „ohne Namen“", not card.collapsed
              and "ohne Namen" in card.title, card.title)
        check("Zeitplan mit den Vorgaben des Webs",
              [app.query_one(f"#sn-{f}-0").value for f in ("hourly", "daily", "weekly", "monthly", "yearly")]
              == ["5", "7", "0", "1", "0"])
        app.query_one("#sn-name-0").value = "ro ot"; await p.pause(0.3)
        check("ungültiger Name: Fehlertext", app.query_one("#sn-name-err-0").display)
        app.query_one("#sn-name-0").value = "root"
        app.query_one("#sn-mountpoint-0").value = "home"; await p.pause(0.3)
        check("Mountpoint ohne /: Fehlertext, Name ok, Titel folgt",
              app.query_one("#sn-mountpoint-err-0").display
              and not app.query_one("#sn-name-err-0").display and card.title == "root")
        app.query_one("#sn-mountpoint-0").value = "/"
        app.query_one("#sn-daily-0").value = "10"; await p.pause(0.3)
        await p.press("f2"); await p.pause(0.3)
        await p.click("#ok"); await p.pause(0.8)
        fresh = client.parse_form("configuration.nix")
        sn = fresh.get("snapper_configs") or []
        check("geschrieben und frisch gelesen: root, /, täglich 10",
              fresh.get("snapper_enable") and len(sn) == 1 and sn[0].get("name") == "root"
              and sn[0].get("mountpoint") == "/" and int(sn[0].get("daily")) == 10, sn)
        await p.press("escape"); await p.pause(0.3)
        tree.select_node(node.children[1]); await p.pause(0.5)
        app.query_one("#sn-del-0").press(); await p.pause(0.5)
        check("✕ entfernt den Eintrag", not app.values["snapper_configs"]
              and not app.query("#sn-card-0"))

asyncio.run(snapper())
finish()
