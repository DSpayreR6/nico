"""Test: NiCo Terminal, Panel für flake.nix wie im Web (sidebar.js
_populateFlakeFormFromFile, _flakeSave, Hosts): Werte aus der Datei,
abhängige Schalter, Vorschau, F2 schreibt, Host anlegen (ungültig,
doppelt, gültig) und löschen (mit Rückfrage), „Aktuelle Liste laden …“
mit der Freigabe-Frage.

Gemeinsamer Aufbau: terminal_env.py (eigene Config, eigener Server).
"""
import asyncio, sys  # noqa: F401
from terminal_env import check, client, finish, cfg as CFG  # noqa: F401
from nico.terminal.app import NicoTerminal  # noqa: E402

print("6w. Panel: flake.nix")
res = client.create_flake()
check("Vorbereitung: flake.nix angelegt", res.get("success") and (CFG / "flake.nix").is_file(), res)
FL = CFG / "flake.nix"


def chapters(app):
    return [str(n.label) for n in app.query_one("#chapters").root.children]


async def open_sub(app, p, chapter):
    await p.press("escape"); await p.pause(0.2)
    tree = app.query_one("#chapters")
    node = next(n for n in tree.root.children if str(n.label).startswith(chapter))
    node.expand(); await p.pause(0.2)
    tree.select_node(node.children[0]); await p.pause(0.5)


async def run():
    app = NicoTerminal(client)
    async with app.run_test(size=(150, 60)) as p:
        await p.pause(0.5)
        app._load_files()
        app._open_file("flake.nix"); await p.pause(0.5)
        check("Kapitel wie im Web", chapters(app) == ["Allgemein", "Inputs", "Outputs",
                                                     "Hosts (nixosConfigurations)"], chapters(app))
        check("Schalter Panel/Text da", app.query_one("#panel-row").display)
        await open_sub(app, p, "Inputs")
        check("Channel aus der Datei", app.query_one("#f-flf_channel").value
              == app.values["flf_channel"] != "")
        check("ohne home-manager: follows verborgen", not app.query_one("#row-flf_hm_follows").display)
        app.query_one("#f-flf_hm_input").value = True; await p.pause(0.6)
        check("home-manager an: follows sichtbar", app.query_one("#row-flf_hm_follows").display)
        check("Vorschau zeigt home-manager", "home-manager" in app.code_text)
        check("noch nicht geschrieben", "home-manager" not in FL.read_text(encoding="utf-8"))
        check("Eingebaute Liste: Knopf da", app.query_one("#fl-channel-net").display
              == (app.fl_channel_source == "off"))
        await p.press("f2"); await p.pause(0.8)
        check("F2 schreibt flake.nix", "home-manager" in FL.read_text(encoding="utf-8"))
        check("danach ohne ungespeicherte Änderungen", app.values == app.saved)

        await open_sub(app, p, "Hosts")
        before = list(app.values["flf_hosts"])
        check("Hosts aus der Datei", len(before) >= 1, before)
        app.query_one("#fh-add-btn").press(); await p.pause(0.3)
        check("Eingabezeile offen", app.query_one("#fh-add-inline").display)
        await p.press(*"9x"); await p.press("enter"); await p.pause(0.5)
        check("ungültiger Name: nicht angelegt", app.values["flf_hosts"] == before)
        app.query_one("#fh-add-input").value = before[0]
        await p.press("enter"); await p.pause(0.5)
        check("doppelt: nicht angelegt", app.values["flf_hosts"] == before)
        app.query_one("#fh-add-input").value = "zweiter"
        await p.press("enter"); await p.pause(0.8)
        check("gültig: angelegt und in flake.nix", "zweiter" in app.values["flf_hosts"]
              and "zweiter" in FL.read_text(encoding="utf-8"), app.values["flf_hosts"])
        i = app.values["flf_hosts"].index("zweiter")
        app.query_one(f"#fh-del-{i}").press(); await p.pause(0.4)
        check("Löschen fragt", type(app.screen).__name__ == "Dialog")
        await p.click("#ok"); await p.pause(0.8)
        check("gelöscht", "zweiter" not in app.values["flf_hosts"]
              and "zweiter" not in FL.read_text(encoding="utf-8"), app.values["flf_hosts"])

        app._open_file("configuration.nix"); await p.pause(0.3)
        check("zurück: Kapitel der Konfiguration", "Home Manager" in chapters(app))

asyncio.run(run())
finish()
