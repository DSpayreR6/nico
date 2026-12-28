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
    await p.press("f2"); await p.pause(0.8)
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
        # Every card starts closed (Martin, 2026-12-28)
        check("eine Karte „nico“, zu", card.title == "nico" and card.collapsed, card.title)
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
        extra = by.get("anna", {})
        check("nico: Beschreibung getrimmt geschrieben", by.get("nico", {}).get("description")
              == "Nico N.", by.get("nico"))
        check("anna: Gruppen, zsh, Passwort",
              extra.get("username") == "anna" and extra.get("groups") == ["wheel", "audio"]
              and extra.get("shell") == "zsh" and extra.get("initial_password") == ""
              and (extra.get("hashed_password") or "").startswith("$y$"), extra)
        # Store as hash is on for a new user (Martin, 2026-12-28): the typed
        # password never reaches the file, only its hash.
        check("Passwort nicht im Klartext geschrieben",
              "geheim" not in str(fresh) and extra.get("_hash") is True, fresh)
        check("Gastzugang geschrieben", fresh.get("guest_user") is True)
        check("Terminal danach ohne ungespeicherte Änderungen", not app._real_changes(),
              app._real_changes())

        await p.press("escape"); await p.pause(0.3)
        tree.select_node(node.children[0]); await p.pause(0.5)
        check("frisch gelesen: zwei Karten, beide zu",
              bool(app.query("#us-card-1")) and app.query_one("#us-card-0").collapsed
              and app.query_one("#us-card-1").collapsed)
        i_anna = [u["username"] for u in app.values["users"]].index("anna")
        check("Passwort da: Schalter an", app.query_one(f"#us-haspw-{i_anna}").value)
        pw = app.query_one(f"#us-initial_password-{i_anna}")
        check("als Hash: Feld zeigt Punkte, ist leer",
              app.query_one(f"#us-hash-{i_anna}").value and pw.password and pw.value == "")
        # Hash off: plain text is meant to be read (Martin, 2026-12-28)
        app.query_one(f"#us-hash-{i_anna}").value = False; await p.pause(0.3)
        pw = app.query_one(f"#us-initial_password-{i_anna}")
        check("Hash aus: Passwort lesbar statt Punkte", pw.password is False)
        pw.value = "klar"; await p.pause(0.3)
        fresh = await save(app, p)
        text = CO.read_text(encoding="utf-8")
        check("Hash aus: Klartext geschrieben, kein Hash mehr",
              'initialPassword = "klar";' in text and "initialHashedPassword" not in text, text)
        await p.press("escape"); await p.pause(0.3)
        tree.select_node(node.children[0]); await p.pause(0.5)
        i_anna = [u["username"] for u in app.values["users"]].index("anna")
        check("Klartext aus der Datei: Hash-Schalter aus",
              app.query_one(f"#us-hash-{i_anna}").value is False
              and app.query_one(f"#us-initial_password-{i_anna}").value == "klar")
        app.query_one(f"#us-haspw-{i_anna}").value = False; await p.pause(0.3)
        fresh = await save(app, p)
        text = CO.read_text(encoding="utf-8")
        check("Schalter aus: Passwort nicht mehr geschrieben",
              "klar" not in text and "initialHashedPassword" not in text, text)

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
