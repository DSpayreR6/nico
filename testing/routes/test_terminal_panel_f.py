"""Test: NiCo Terminal, Panel – Benutzer wie im Web (users.js): eine Karte
je Benutzer, der erste ist der Hauptbenutzer des Formulars, die weiteren
extra_users; ✕ beim letzten gesperrt; Passwort nur mit seinem Schalter.

Gemeinsamer Aufbau: terminal_env.py (eigene Config, eigener Server).
"""
import asyncio, sys  # noqa: F401
from terminal_env import CO, check, client, finish  # noqa: F401
from nico.terminal.app import NicoTerminal  # noqa: E402

print("6q. Panel: Kapitel Benutzer echt")


async def save(app, p):
    await p.press("f2"); await p.pause(0.3)
    await p.click("#ok"); await p.pause(0.8)
    return client.parse_form("configuration.nix")


async def users():
    app = NicoTerminal(client)
    async with app.run_test(size=(150, 60)) as p:
        await p.pause(0.5)
        tree = app.query_one("#chapters")
        node = next(n for n in tree.root.children if str(n.label) == "Benutzer")
        node.expand(); await p.pause(0.2)
        tree.select_node(node.children[0]); await p.pause(0.5)
        card = app.query_one("#us-card-0")
        check("eine Karte „nico“, offen", card.title == "nico" and not card.collapsed, card.title)
        check("letzter Benutzer: ✕ gesperrt", app.query_one("#us-del-0").disabled)
        check("ohne Passwort: Feld verborgen", not app.query_one("#us-initial_password-0").display)

        app.query_one("#us-add").press(); await p.pause(0.5)
        new = app.query_one("#us-card-1")
        check("neue Karte offen, „Neuer Benutzer“, Gruppe networkmanager",
              not new.collapsed and new.title == "Neuer Benutzer"
              and app.query_one("#us-groups-1").value == "networkmanager", new.title)
        check("jetzt zwei: ✕ frei", not app.query_one("#us-del-0").disabled)
        app.query_one("#us-username-1").value = "anna"; await p.pause(0.2)
        check("Titel folgt dem Namen", new.title == "anna", new.title)
        app.query_one("#us-groups-1").value = "wheel audio"
        app.query_one("#us-haspw-1").value = True; await p.pause(0.3)
        check("Passwort-Schalter an: Feld da", app.query_one("#us-initial_password-1").display)
        app.query_one("#us-initial_password-1").value = "geheim"
        app.query_one("#us-shell-1").value = "zsh"
        app.query_one("#us-description-0").value = " Nico N. "
        app.query_one("#f-guest_user").value = True; await p.pause(0.4)
        fresh = await save(app, p)
        # Reading sorts the users by name (importer, as in the web): anna is
        # the form's primary user now, nico the extra one.
        by = {u["username"]: u for u in app.values["users"]}
        extra = {**by.get("anna", {}), "initial_password": fresh.get("user_initial_password")
                 if fresh.get("username") == "anna" else by.get("anna", {}).get("initial_password")}
        check("nico: Beschreibung getrimmt geschrieben", by.get("nico", {}).get("description")
              == "Nico N.", by.get("nico"))
        check("anna: Gruppen, zsh, Passwort",
              extra.get("username") == "anna" and extra.get("groups") == ["wheel", "audio"]
              and extra.get("shell") == "zsh" and extra.get("initial_password") == "geheim", extra)
        check("Gastzugang geschrieben", fresh.get("guest_user") is True)
        check("Terminal danach ohne ungespeicherte Änderungen", not app._real_changes(),
              app._real_changes())

        await p.press("escape"); await p.pause(0.3)
        tree.select_node(node.children[0]); await p.pause(0.5)
        check("frisch gelesen: zwei Karten, die erste offen",
              bool(app.query("#us-card-1")) and not app.query_one("#us-card-0").collapsed
              and app.query_one("#us-card-1").collapsed)
        i_anna = [u["username"] for u in app.values["users"]].index("anna")
        check("Passwort da: Schalter an", app.query_one(f"#us-haspw-{i_anna}").value)
        app.query_one(f"#us-haspw-{i_anna}").value = False; await p.pause(0.3)
        fresh = await save(app, p)
        check("Schalter aus: Passwort nicht mehr geschrieben",
              "geheim" not in CO.read_text(encoding="utf-8"))

        await p.press("escape"); await p.pause(0.3)
        tree.select_node(node.children[0]); await p.pause(0.5)
        i_anna = [u["username"] for u in app.values["users"]].index("anna")
        app.query_one(f"#us-del-{i_anna}").press(); await p.pause(0.5)
        check("✕ entfernt anna", [u["username"] for u in app.values["users"]] == ["nico"]
              and not app.query("#us-card-1"))
        check("Fokus bleibt in den Feldern", app.pane == "fields", app.pane)
        fresh = await save(app, p)
        check("geschrieben: nur nico", fresh.get("username") == "nico"
              and not fresh.get("extra_users"), (fresh.get("username"), fresh.get("extra_users")))

asyncio.run(users())
finish()
